"""SQLite catalog of .pkg files and the install log.

- One connection per call (`sqlite3` objects must not cross threads; the queue worker, the watcher
  and request threads all use the catalog).
- Read-check-write operations (status changes) run in `BEGIN IMMEDIATE` transactions, so two
  threads can never both move the same package out of a state.
- `set_status` enforces `models.ALLOWED_TRANSITIONS`.
- Tokens: `secrets.token_urlsafe(24)`, never derived from the path; rotated when the file changes.
- `delete()` removes the row (and the cached icon) only — never the .pkg file.
- `hide()` keeps the row but leaves it out of the lists: deleting it instead made the watcher re-add the
  still-present file as a brand-new package at the next start (seen 2026-12-29: hidden 4 times). A hidden
  file that changes on disk is shown again.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ps5hub.models import (
    InvalidTransition,
    Package,
    PackageStatus,
    PkgInfo,
    PkgKind,
    can_transition,
)

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS packages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT    NOT NULL,
    path_key      TEXT    NOT NULL UNIQUE,      -- normcase(path): Windows paths are case-insensitive
    file_size     INTEGER NOT NULL,
    file_mtime_ns INTEGER,
    sha256        TEXT,
    content_id    TEXT,
    title_id      TEXT,
    title         TEXT,
    app_ver       TEXT,
    version       TEXT,
    category      TEXT,
    pkg_kind      TEXT    NOT NULL DEFAULT 'unknown',
    icon_path     TEXT,
    status        TEXT    NOT NULL,
    error         TEXT,
    token         TEXT    NOT NULL UNIQUE,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    hidden        INTEGER NOT NULL DEFAULT 0     -- 1 = "Ẩn khỏi danh sách"
);
CREATE INDEX IF NOT EXISTS idx_packages_title   ON packages(title_id);
CREATE INDEX IF NOT EXISTS idx_packages_content ON packages(content_id, app_ver);

CREATE TABLE IF NOT EXISTS install_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    package_id INTEGER REFERENCES packages(id) ON DELETE SET NULL,
    action     TEXT NOT NULL,
    result     TEXT NOT NULL,
    message    TEXT NOT NULL DEFAULT '',
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_log_at ON install_log(at);
"""


class PackageNotFound(LookupError):
    def __init__(self, package_id: int) -> None:
        super().__init__(f"Không có package #{package_id}")
        self.package_id = package_id


class DuplicatePackage(Exception):
    """Same content_id + app_ver already in catalog."""

    def __init__(self, existing_id: int) -> None:
        super().__init__(f"Gói trùng với package #{existing_id}")
        self.existing_id = existing_id


@dataclass(frozen=True)
class TitleGroup:
    title_id: str
    title: str | None
    packages: list[Package]  # sorted by install order
    has_base: bool


@dataclass(frozen=True)
class InstallLogEntry:
    id: int
    package_id: int | None
    action: str
    result: str
    message: str
    at: datetime


@dataclass(frozen=True)
class RegisterResult:
    package: Package
    needs_parse: bool  # True: new file, file changed on disk, or never parsed successfully


def path_key(path: Path) -> str:
    return os.path.normcase(str(path))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _new_token() -> str:
    return secrets.token_urlsafe(24)


def install_sort_key(p: Package) -> tuple[int, str, int]:
    return (p.pkg_kind.install_order, p.app_ver or "", p.id)


class Catalog:
    def __init__(self, db_path: Path, icons_dir: Path) -> None:
        self.db_path = Path(db_path)
        self.icons_dir = Path(icons_dir)

    # ------------------------------------------------------------ connection helpers

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
        finally:
            conn.close()

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Write transaction, taken immediately so read-check-write is atomic across threads."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    def init_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(packages)")}
            if "hidden" not in columns:  # v1 database (≤ 0.4.0)
                conn.execute("ALTER TABLE packages ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ------------------------------------------------------------ files

    def add_file(self, path: Path) -> Package:
        """Register a file seen in the inbox (status NEW). Returns existing row if path already known."""
        st = Path(path).stat()
        return self.register_file(path, st.st_size, st.st_mtime_ns).package

    def register_file(self, path: Path, file_size: int, mtime_ns: int) -> RegisterResult:
        """Insert a new file as NEW, or detect that a known file changed on disk.

        A changed file (size/mtime differ) goes back to NEW with a fresh token — unless it is in the
        install queue right now (QUEUED/SENDING): then it is left alone and needs_parse is False.
        """
        path = Path(path)
        key = path_key(path)
        now = _now()
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM packages WHERE path_key = ?", (key,)).fetchone()
            if row is None:
                cur = conn.execute(
                    "INSERT INTO packages (path, path_key, file_size, file_mtime_ns, status, token, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (str(path), key, file_size, mtime_ns, PackageStatus.NEW.value, _new_token(), now, now),
                )
                pkg = self._get(conn, cur.lastrowid)
                return RegisterResult(pkg, needs_parse=True)

            pkg = _row_to_package(row)
            if pkg.file_size == file_size and pkg.file_mtime_ns == mtime_ns:
                if pkg.hidden:  # the user hid this exact file: keep it out of sight, do not re-parse
                    return RegisterResult(pkg, needs_parse=False)
                if pkg.error and pkg.status in (
                    PackageStatus.PARSED,
                    PackageStatus.SENT,
                    PackageStatus.INSTALLED_VERIFIED,
                ):
                    conn.execute("UPDATE packages SET error = NULL, updated_at = ? WHERE id = ?", (now, pkg.id))
                    pkg = self._get(conn, pkg.id)
                return RegisterResult(pkg, needs_parse=pkg.status is PackageStatus.NEW)
            if not can_transition(pkg.status, PackageStatus.NEW) and pkg.status is not PackageStatus.NEW:
                return RegisterResult(pkg, needs_parse=False)  # in the queue: do not touch

            conn.execute(
                "UPDATE packages SET file_size = ?, file_mtime_ns = ?, status = ?, token = ?, sha256 = NULL,"
                " content_id = NULL, title_id = NULL, title = NULL, app_ver = NULL, version = NULL,"
                " category = NULL, pkg_kind = 'unknown', error = NULL, hidden = 0, updated_at = ? WHERE id = ?",
                (file_size, mtime_ns, PackageStatus.NEW.value, _new_token(), now, pkg.id),
            )
            self._remove_icon(pkg)
            conn.execute("UPDATE packages SET icon_path = NULL WHERE id = ?", (pkg.id,))
            return RegisterResult(self._get(conn, pkg.id), needs_parse=True)

    def set_parsed(self, package_id: int, info: PkgInfo) -> Package:
        """Store metadata + icon, status → PARSED. Raises DuplicatePackage (package stays NEW)."""
        with self._tx() as conn:
            pkg = self._get(conn, package_id)
            if not can_transition(pkg.status, PackageStatus.PARSED):
                raise InvalidTransition(pkg.status, PackageStatus.PARSED)
            if info.content_id:
                rows = conn.execute(
                    "SELECT id, path FROM packages WHERE content_id = ? AND app_ver IS ? AND id != ?"
                    " AND status NOT IN ('new', 'invalid') AND hidden = 0",
                    (info.content_id, info.app_ver, package_id),
                ).fetchall()
            else:  # no CONTENT_ID (homebrew): "" would match every other id-less package
                rows = conn.execute(
                    "SELECT id, path FROM packages WHERE content_id = '' AND title_id = ? AND pkg_kind = ?"
                    " AND app_ver IS ? AND id != ? AND status NOT IN ('new', 'invalid') AND hidden = 0",
                    (info.title_id, info.pkg_kind.value, info.app_ver, package_id),
                ).fetchall()
            dup = next((r for r in rows if Path(r["path"]).is_file()), None)
            if dup is not None:
                raise DuplicatePackage(dup["id"])

            icon_path = self._write_icon(package_id, info.icon_png)
            conn.execute(
                "UPDATE packages SET content_id = ?, title_id = ?, title = ?, app_ver = ?, version = ?,"
                " category = ?, pkg_kind = ?, icon_path = ?, status = ?, error = NULL, updated_at = ?"
                " WHERE id = ?",
                (
                    info.content_id,
                    info.title_id,
                    info.title,
                    info.app_ver,
                    info.version,
                    info.category,
                    info.pkg_kind.value,
                    str(icon_path) if icon_path else None,
                    PackageStatus.PARSED.value,
                    _now(),
                    package_id,
                ),
            )
            return self._get(conn, package_id)

    def set_status(self, package_id: int, status: PackageStatus, error: str | None = None) -> Package:
        """Move to `status` (enforcing ALLOWED_TRANSITIONS) and set `error` (None clears it)."""
        with self._tx() as conn:
            pkg = self._get(conn, package_id)
            if not can_transition(pkg.status, status):
                raise InvalidTransition(pkg.status, status)
            conn.execute(
                "UPDATE packages SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                (status.value, error, _now(), package_id),
            )
            return self._get(conn, package_id)

    def set_error(self, package_id: int, error: str | None) -> Package:
        """Set/clear the error text without changing the status (e.g. "file still copying")."""
        with self._tx() as conn:
            self._get(conn, package_id)
            conn.execute("UPDATE packages SET error = ?, updated_at = ? WHERE id = ?", (error, _now(), package_id))
            return self._get(conn, package_id)

    def set_sha256(self, package_id: int, sha256: str) -> None:
        with self._tx() as conn:
            self._get(conn, package_id)
            conn.execute("UPDATE packages SET sha256 = ? WHERE id = ?", (sha256, package_id))

    def relocate(self, package_id: int, new_path: Path, *, clear_error_if: str | None = None) -> Package | None:
        """Point an existing row at `new_path` when the portable app folder was moved/copied.

        Returns None if another row already owns `new_path`. Refreshes `icon_path` to the current
        `icons_dir` when an icon is cached.
        """
        new_path = Path(new_path)
        new_key = path_key(new_path)
        with self._tx() as conn:
            pkg = self._get(conn, package_id)
            clash = conn.execute(
                "SELECT id FROM packages WHERE path_key = ? AND id != ?", (new_key, package_id)
            ).fetchone()
            if clash is not None:
                return None
            icon = self.icon_file(package_id)
            new_icon = (
                str(icon)
                if (pkg.icon_path and icon.is_file())
                else (str(pkg.icon_path) if pkg.icon_path else None)
            )
            new_error = None if (clear_error_if and pkg.error == clear_error_if) else pkg.error
            conn.execute(
                "UPDATE packages SET path = ?, path_key = ?, icon_path = ?, error = ?, updated_at = ? WHERE id = ?",
                (str(new_path), new_key, new_icon, new_error, _now(), package_id),
            )
            return self._get(conn, package_id)

    # ------------------------------------------------------------ queries

    def get(self, package_id: int) -> Package | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM packages WHERE id = ?", (package_id,)).fetchone()
        return _row_to_package(row) if row else None

    def require(self, package_id: int) -> Package:
        pkg = self.get(package_id)
        if pkg is None:
            raise PackageNotFound(package_id)
        return pkg

    def get_by_token(self, token: str) -> Package | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM packages WHERE token = ?", (token,)).fetchone()
        return _row_to_package(row) if row else None

    def get_by_path(self, path: Path) -> Package | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM packages WHERE path_key = ?", (path_key(Path(path)),)).fetchone()
        return _row_to_package(row) if row else None

    def list_all(self) -> list[Package]:
        """Every row, hidden ones included (startup recovery / inbox reconcile)."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM packages ORDER BY id").fetchall()
        return [_row_to_package(r) for r in rows]

    def list_visible(self) -> list[Package]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM packages WHERE hidden = 0 ORDER BY id").fetchall()
        return [_row_to_package(r) for r in rows]

    def list_title(self, title_id: str, *, include_hidden: bool = False) -> list[Package]:
        """Packages of a title in install order. include_hidden: also those the user hid (e.g. a sent base)."""
        sql = "SELECT * FROM packages WHERE title_id = ?" + ("" if include_hidden else " AND hidden = 0")
        with self._connect() as conn:
            rows = conn.execute(sql, (title_id,)).fetchall()
        return sorted((_row_to_package(r) for r in rows), key=install_sort_key)

    def list_grouped(self) -> list[TitleGroup]:
        """Visible packages with a title_id, grouped per title, each group sorted in install order.

        Groups are sorted by title name. Packages without metadata (NEW/INVALID) are in list_ungrouped().
        """
        groups: dict[str, list[Package]] = {}
        for pkg in self.list_visible():
            if pkg.title_id:
                groups.setdefault(pkg.title_id, []).append(pkg)
        result = []
        for title_id, pkgs in groups.items():
            pkgs.sort(key=install_sort_key)
            base = next((p for p in pkgs if p.pkg_kind is PkgKind.BASE), None)
            title = (base or pkgs[0]).title
            result.append(TitleGroup(title_id=title_id, title=title, packages=pkgs, has_base=base is not None))
        result.sort(key=lambda g: ((g.title or g.title_id).casefold(), g.title_id))
        return result

    def list_ungrouped(self) -> list[Package]:
        return [p for p in self.list_visible() if not p.title_id]

    def hidden_count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM packages WHERE hidden = 1").fetchone()[0]

    def hide(self, package_id: int) -> Package:
        """Leave a package out of the lists (row, status and history kept). Never touches the file."""
        with self._tx() as conn:
            self._get(conn, package_id)
            conn.execute("UPDATE packages SET hidden = 1, updated_at = ? WHERE id = ?", (_now(), package_id))
            return self._get(conn, package_id)

    def unhide_all(self) -> list[int]:
        """Show every hidden package again. Returns their ids."""
        with self._tx() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM packages WHERE hidden = 1 ORDER BY id")]
            conn.execute("UPDATE packages SET hidden = 0, updated_at = ? WHERE hidden = 1", (_now(),))
        return ids

    def has_base(self, title_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM packages WHERE title_id = ? AND pkg_kind = 'base' AND status != 'invalid' LIMIT 1",
                (title_id,),
            ).fetchone()
        return row is not None

    # ------------------------------------------------------------ delete

    def delete(self, package_id: int) -> None:
        """Remove the row and its cached icon. Never touches the .pkg file."""
        with self._tx() as conn:
            pkg = self._get(conn, package_id)
            conn.execute("DELETE FROM packages WHERE id = ?", (package_id,))
        self._remove_icon(pkg)

    # ------------------------------------------------------------ log

    def log(self, package_id: int | None, action: str, result: str, message: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO install_log (package_id, action, result, message, at) VALUES (?, ?, ?, ?, ?)",
                (package_id, action, result, message, _now()),
            )

    def list_logs(self, limit: int = 200) -> list[InstallLogEntry]:
        limit = max(1, min(int(limit), 5000))
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM install_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [
            InstallLogEntry(
                id=r["id"],
                package_id=r["package_id"],
                action=r["action"],
                result=r["result"],
                message=r["message"],
                at=datetime.fromisoformat(r["at"]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------ internals

    def _get(self, conn: sqlite3.Connection, package_id: int) -> Package:
        row = conn.execute("SELECT * FROM packages WHERE id = ?", (package_id,)).fetchone()
        if row is None:
            raise PackageNotFound(package_id)
        return _row_to_package(row)

    def icon_file(self, package_id: int) -> Path:
        return self.icons_dir / f"{int(package_id)}.png"

    def _write_icon(self, package_id: int, png: bytes | None) -> Path | None:
        if not png:
            return None
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        target = self.icon_file(package_id)
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(png)
        os.replace(tmp, target)
        return target

    def _remove_icon(self, pkg: Package) -> None:
        with contextlib.suppress(OSError):
            self.icon_file(pkg.id).unlink(missing_ok=True)


def _row_to_package(sql_row: sqlite3.Row) -> Package:
    row = dict(sql_row)  # plain mapping: column name → value
    return Package(
        id=row["id"],
        path=Path(row["path"]),
        file_size=row["file_size"],
        file_mtime_ns=row["file_mtime_ns"],
        status=PackageStatus(row["status"]),
        token=row["token"],
        content_id=row["content_id"],
        title_id=row["title_id"],
        title=row["title"],
        app_ver=row["app_ver"],
        version=row["version"],
        category=row["category"],
        pkg_kind=PkgKind(row["pkg_kind"]),
        icon_path=Path(row["icon_path"]) if row["icon_path"] else None,
        sha256=row["sha256"],
        error=row["error"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        hidden=bool(row.get("hidden", 0)),
    )

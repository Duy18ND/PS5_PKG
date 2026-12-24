"""Which games are installed on the PS5 — READ-ONLY, over the PS5's own FTP server.

etaHEN / Elf Arsenal run an FTP server on the PS5 (ftpsrv, port 2121, anonymous, passive mode works;
active mode does not — docs/PS5_ENV.md). The PS5 keeps its game library in
`/system_data/priv/mms/app.db` (SQLite, table `tbl_contentinfo`: one row per installed app/game,
verified 2026-12-23 on PS5 10.40: 7th Sector / Outlast appeared there right after installing).

Safety rules (keep them):
- Only RETR one file. Never STOR / DELE / RNFR / SITE / KILL or anything that changes the PS5.
- Only the PS5's LAN IP from config (validated private in config.py) — never anything else.
- Rare: answers are cached (CACHE_SECONDS); the UI's "Kiểm tra lại" cannot go below REFRESH_MIN_SECONDS.
- Never raises to callers: a PS5 that is off / FTP not running → `available=False` + a reason.
"""

from __future__ import annotations

import ftplib
import logging
import os
import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("ps5hub.ps5library")

APP_DB_PATH = "/system_data/priv/mms/app.db"
CACHE_SECONDS = 60.0
REFRESH_MIN_SECONDS = 10.0
FTP_TIMEOUT = 8.0
MAX_DB_BYTES = 64 * 1024 * 1024  # app.db is ~0.6 MB; refuse anything absurd

# fetch(dest) downloads app.db from the PS5 to `dest` (raises on any problem).
Fetcher = Callable[[Path], None]


@dataclass(frozen=True)
class InstalledTitle:
    title_id: str
    content_id: str
    name: str


@dataclass(frozen=True)
class LibrarySnapshot:
    available: bool
    reason: str | None = None
    checked_at: str | None = None  # ISO-8601 UTC of the last successful read
    titles: dict[str, InstalledTitle] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "available": self.available,
            "reason": self.reason,
            "checked_at": self.checked_at,
            "count": len(self.titles),  # everything in the library (PS5 games, apps, homebrew…)
            "ps4_count": sum(1 for tid in self.titles if tid.startswith("CUSA")),  # PS4 games
            "titles": {
                t.title_id: {"content_id": t.content_id, "name": t.name} for t in self.titles.values()
            },
        }


DISABLED = LibrarySnapshot(available=False, reason="Đã tắt (ps5.library_check = false trong config.toml)")


def ftp_fetcher(host: str, port: int, timeout: float = FTP_TIMEOUT) -> Fetcher:
    """Download APP_DB_PATH from the PS5 FTP server (passive mode, anonymous)."""

    def fetch(dest: Path) -> None:
        received = 0
        with ftplib.FTP() as ftp, open(dest, "wb") as out:
            ftp.connect(host, port, timeout=timeout)
            ftp.login()
            ftp.set_pasv(True)

            def write(chunk: bytes) -> None:
                nonlocal received
                received += len(chunk)
                if received > MAX_DB_BYTES:
                    raise ValueError("app.db trên PS5 lớn bất thường — bỏ qua")
                out.write(chunk)

            ftp.retrbinary(f"RETR {APP_DB_PATH}", write)

    return fetch


def read_installed(db_file: Path) -> dict[str, InstalledTitle]:
    """Installed titles from a copy of the PS5's app.db (opened read-only)."""
    uri = Path(db_file).resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    try:
        rows = conn.execute("SELECT titleId, contentId, titleName FROM tbl_contentinfo").fetchall()
    finally:
        conn.close()
    titles: dict[str, InstalledTitle] = {}
    for title_id, content_id, name in rows:
        if not title_id:
            continue
        tid = str(title_id).strip().upper()
        titles[tid] = InstalledTitle(title_id=tid, content_id=str(content_id or ""), name=str(name or ""))
    return titles


class Ps5Library:
    """Cached, thread-safe view of the PS5 game library."""

    def __init__(
        self,
        fetch: Fetcher,
        tmp_dir: Path,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._tmp_dir = Path(tmp_dir)
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: tuple[float, LibrarySnapshot] | None = None
        self._last_good: LibrarySnapshot | None = None

    def snapshot(self, *, refresh: bool = False) -> LibrarySnapshot:
        with self._lock:
            now = self._clock()
            max_age = REFRESH_MIN_SECONDS if refresh else CACHE_SECONDS
            if self._cache is not None and now - self._cache[0] < max_age:
                return self._cache[1]
            snap = self._read()
            self._cache = (self._clock(), snap)
            return snap

    def _read(self) -> LibrarySnapshot:
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="ps5_app_", suffix=".db", dir=self._tmp_dir)
        os.close(fd)
        tmp = Path(name)
        try:
            self._fetch(tmp)
            titles = read_installed(tmp)
        except (OSError, EOFError, ftplib.Error) as exc:
            log.info("Không đọc được danh sách game trên PS5 qua FTP: %s", exc)
            return self._failed(f"Không kết nối được FTP của PS5 ({exc}) — PS5 tắt hoặc chưa chạy etaHEN/FTP?")
        except (sqlite3.Error, ValueError) as exc:
            log.warning("Danh sách game trên PS5 không đọc được: %s", exc)
            return self._failed(f"Không đọc được danh sách game trên PS5 ({exc})")
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        snap = LibrarySnapshot(
            available=True, checked_at=datetime.now(timezone.utc).isoformat(), titles=titles
        )
        self._last_good = snap
        return snap

    def _failed(self, reason: str) -> LibrarySnapshot:
        """Keep showing the last good list (marked stale) rather than blanking every badge."""
        if self._last_good is not None:
            return LibrarySnapshot(
                available=False, reason=reason, checked_at=self._last_good.checked_at, titles=self._last_good.titles
            )
        return LibrarySnapshot(available=False, reason=reason)

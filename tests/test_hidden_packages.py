"""v0.4.1: "Ẩn khỏi danh sách" is persistent.

Seen 2026-12-29 on the real PC: hiding deleted the catalog row, so the watcher re-added the still-present
file as a new package (FC27Unlock.pkg was hidden 4 times) and a hidden, already-installed game came back
as "not installed" after a restart.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ps5hub.catalog import Catalog
from ps5hub.config import Config
from ps5hub.ingest import Ingestor
from ps5hub.install_queue import InstallQueue
from ps5hub.main import create_ui_app
from ps5hub.models import PackageStatus
from ps5hub.services import Services, build_services
from tests.pkgbuilder import PkgSpec, build_pkg, default_sfo

S = PackageStatus
LOCAL = "http://127.0.0.1:8000"
UPDATE = default_sfo(CATEGORY="gp", APP_VER="01.05")
OTHER = "UP0000-CUSA99999_00-OTHERGAME0000000"


class _OnlineDpi:
    timeout = 1.0

    def ping(self) -> bool:
        return True


@pytest.fixture
def services(config: Config) -> Services:
    config.ensure_dirs()
    return build_services(config, pkg_host="192.168.1.10", with_watcher=False)


def _client(services: Services) -> TestClient:
    return TestClient(create_ui_app(services.config, services), base_url=LOCAL)


def _add(services: Services, name: str, data: bytes | None = None) -> int:
    path = services.config.paths.inbox_dir / name
    path.write_bytes(data if data is not None else build_pkg(PkgSpec.game()))
    services.ingestor.handle_ready(path)
    return services.catalog.get_by_path(path).id


def _restart(services: Services) -> Ingestor:
    """What the next app start does: a fresh ingestor (and watcher) report every file in the inbox again."""
    ingestor = Ingestor(services.catalog)
    ingestor.reconcile_inbox(services.config.paths.inbox_dir)
    for path in sorted(services.config.paths.inbox_dir.glob("*.pkg")):
        ingestor.handle_ready(path)
    return ingestor


def _visible_ids(services: Services) -> set[int]:
    body = _client(services).get("/api/games").json()
    return {p["id"] for g in body["titles"] for p in g["packages"]} | {p["id"] for p in body["others"]}


def test_hidden_invalid_file_stays_hidden_after_restart(services: Services) -> None:
    pid = _add(services, "FC27Unlock.pkg", b"\x7fFIH" + b"\0" * 5000)  # PS5 pkg → INVALID
    assert services.catalog.get(pid).status is S.INVALID
    assert _client(services).delete(f"/api/packages/{pid}").status_code == 200

    _restart(services)
    rows = services.catalog.list_all()
    assert [p.id for p in rows] == [pid]  # no new row for the same file
    assert rows[0].hidden
    assert pid not in _visible_ids(services)
    assert _client(services).get("/api/games").json()["hidden_count"] == 1


def test_hidden_sent_game_keeps_its_state(services: Services) -> None:
    pid = _add(services, "game.pkg")
    for status in (S.QUEUED, S.SENDING, S.SENT):
        services.catalog.set_status(pid, status)
    assert _client(services).delete(f"/api/packages/{pid}").status_code == 200

    _restart(services)
    pkg = services.catalog.get(pid)
    assert pkg.status is S.SENT and pkg.hidden


def test_unhide_all(services: Services) -> None:
    a = _add(services, "a.pkg")
    b = _add(services, "b.pkg", build_pkg(PkgSpec.game(default_sfo(CONTENT_ID=OTHER, TITLE_ID="CUSA99999"), content_id=OTHER)))
    client = _client(services)
    client.delete(f"/api/packages/{a}")
    client.delete(f"/api/packages/{b}")
    assert _visible_ids(services) == set()

    body = client.post("/api/catalog/unhide-all").json()
    assert sorted(body["unhidden"]) == sorted([a, b])
    assert _visible_ids(services) == {a, b}
    assert client.get("/api/games").json()["hidden_count"] == 0
    assert any(e["action"] == "unhide" for e in client.get("/api/logs").json())


def test_changed_file_is_shown_again(services: Services) -> None:
    pid = _add(services, "a.pkg", b"junk" * 500)
    _client(services).delete(f"/api/packages/{pid}")
    path = services.config.paths.inbox_dir / "a.pkg"
    path.write_bytes(build_pkg(PkgSpec.game()))  # the user replaced the broken file
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 10**9))

    _restart(services)
    pkg = services.catalog.get(pid)
    assert not pkg.hidden and pkg.status is S.PARSED


def test_hidden_row_dropped_with_its_file(services: Services) -> None:
    """Even a SENT row: kept, it would silently hide a later copy of the same file."""
    pid = _add(services, "game.pkg")
    for status in (S.QUEUED, S.SENDING, S.SENT):
        services.catalog.set_status(pid, status)
    services.catalog.hide(pid)
    (services.config.paths.inbox_dir / "game.pkg").unlink()
    _restart(services)
    assert services.catalog.get(pid) is None


def test_hide_with_missing_file_just_removes(services: Services) -> None:
    pid = _add(services, "a.pkg")
    (services.config.paths.inbox_dir / "a.pkg").unlink()
    assert _client(services).delete(f"/api/packages/{pid}").status_code == 200
    assert services.catalog.get(pid) is None


def test_hidden_base_is_not_a_duplicate_of_a_new_copy(services: Services) -> None:
    pid = _add(services, "base.pkg")
    services.catalog.hide(pid)
    copy = _add(services, "base (2).pkg")  # same content: would be "Trùng với gói #1" (invisible) before
    assert services.catalog.get(copy).status is S.PARSED


def test_hidden_installed_base_still_counts_for_updates(services: Services) -> None:
    base = _add(services, "base.pkg")
    for status in (S.QUEUED, S.SENDING, S.SENT):
        services.catalog.set_status(base, status)
    services.catalog.hide(base)
    upd = _add(services, "upd.pkg", build_pkg(PkgSpec.game(UPDATE)))

    queue = InstallQueue(services.catalog, _OnlineDpi(), url_for_token=lambda t: "", min_gap_seconds=0)
    queue.enqueue(upd)  # no MissingBase: the base is on the PS5, only hidden in the tool
    assert services.catalog.get(upd).status is S.QUEUED


def test_install_all_skips_hidden_packages(services: Services) -> None:
    base = _add(services, "base.pkg")
    upd = _add(services, "upd.pkg", build_pkg(PkgSpec.game(UPDATE)))
    services.catalog.hide(upd)
    queue = InstallQueue(services.catalog, _OnlineDpi(), url_for_token=lambda t: "", min_gap_seconds=0)
    assert queue.enqueue_title("CUSA12345") == [base]


def test_v1_database_is_migrated(tmp_path: Path) -> None:
    db = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE packages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, path_key TEXT NOT NULL UNIQUE,
            file_size INTEGER NOT NULL, file_mtime_ns INTEGER, sha256 TEXT, content_id TEXT, title_id TEXT,
            title TEXT, app_ver TEXT, version TEXT, category TEXT, pkg_kind TEXT NOT NULL DEFAULT 'unknown',
            icon_path TEXT, status TEXT NOT NULL, error TEXT, token TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO packages (path, path_key, file_size, status, token, created_at, updated_at)
        VALUES ('C:\\inbox\\a.pkg', 'c:\\inbox\\a.pkg', 10, 'sent', 'tok_tok_tok_tok_tok_1',
                '2026-12-24T00:00:00+00:00', '2026-12-24T00:00:00+00:00');
        PRAGMA user_version = 1;
        """
    )
    conn.close()

    catalog = Catalog(db, tmp_path / "icons")
    catalog.init_schema()
    catalog.init_schema()  # idempotent
    [pkg] = catalog.list_visible()
    assert pkg.status is S.SENT and not pkg.hidden
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2

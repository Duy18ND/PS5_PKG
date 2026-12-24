"""T14: read-only PS5 library over FTP, "Xóa file trên PC" (Recycle Bin), hide wording."""

from __future__ import annotations

import ftplib
import sqlite3
from pathlib import Path

import pytest

from ps5hub import ps5library
from ps5hub.api import routes
from ps5hub.config import Config, ConfigError, parse_config
from ps5hub.models import PackageStatus
from ps5hub.ps5library import DISABLED, Ps5Library, ftp_fetcher, read_installed
from ps5hub.services import Services, build_services
from ps5hub.trash import TrashError, send_to_trash
from tests.test_api import add_pkg, client_for

S = PackageStatus


def _make_app_db(path: Path, rows: list[tuple[str, str, str]]) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE tbl_contentinfo (titleId TEXT, contentId TEXT, titleName TEXT, size INTEGER)")
    conn.executemany("INSERT INTO tbl_contentinfo VALUES (?, ?, ?, 1)", rows)
    conn.commit()
    conn.close()


ROWS = [
    ("CUSA15841", "EP1661-CUSA15841_00-SYPS47THSECTOR00", "7th Sector"),
    ("cusa00325", "UP2113-CUSA00325_00-OUTLAST000000000", "Outlast"),
    ("", "junk", "no title id"),
]


class FakeFetch:
    def __init__(self, rows=ROWS, error: Exception | None = None) -> None:
        self.rows, self.error, self.calls = rows, error, 0

    def __call__(self, dest: Path) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error
        Path(dest).unlink()
        _make_app_db(Path(dest), self.rows)


# ---------------------------------------------------------------- ps5library


def test_read_installed(tmp_path: Path) -> None:
    db = tmp_path / "app.db"
    _make_app_db(db, ROWS)
    titles = read_installed(db)
    assert set(titles) == {"CUSA15841", "CUSA00325"}  # upper-cased, empty title ids skipped
    assert titles["CUSA00325"].name == "Outlast"


def test_library_caches_and_cleans_temp(tmp_path: Path) -> None:
    now = [100.0]
    fetch = FakeFetch()
    lib = Ps5Library(fetch, tmp_path / "tmp", clock=lambda: now[0])
    snap = lib.snapshot()
    assert snap.available and snap.checked_at and set(snap.titles) == {"CUSA15841", "CUSA00325"}
    assert snap.to_json()["count"] == 2 and snap.to_json()["ps4_count"] == 2 and "CUSA15841" in snap.to_json()["titles"]
    lib.snapshot()
    lib.snapshot(refresh=True)  # younger than REFRESH_MIN_SECONDS: still cached
    assert fetch.calls == 1
    now[0] += ps5library.REFRESH_MIN_SECONDS + 1
    lib.snapshot(refresh=True)
    assert fetch.calls == 2
    now[0] += ps5library.CACHE_SECONDS + 1
    lib.snapshot()
    assert fetch.calls == 3
    assert list((tmp_path / "tmp").iterdir()) == []  # temp copies of app.db never pile up


@pytest.mark.parametrize(
    "error, text",
    [
        (ConnectionRefusedError("refused"), "Không kết nối được FTP"),
        (ftplib.error_perm("550 no such file"), "Không kết nối được FTP"),
        (ValueError("app.db trên PS5 lớn bất thường"), "Không đọc được danh sách"),
    ],
)
def test_library_failure_is_reported_not_raised(tmp_path: Path, error: Exception, text: str) -> None:
    snap = Ps5Library(FakeFetch(error=error), tmp_path).snapshot()
    assert snap.available is False and text in snap.reason and snap.titles == {}


def test_library_failure_keeps_last_good_list(tmp_path: Path) -> None:
    now = [0.0]
    fetch = FakeFetch()
    lib = Ps5Library(fetch, tmp_path, clock=lambda: now[0])
    good = lib.snapshot()
    fetch.error = OSError("timed out")
    now[0] += ps5library.CACHE_SECONDS + 1
    stale = lib.snapshot()
    assert stale.available is False and stale.titles == good.titles and stale.checked_at == good.checked_at


def test_library_not_a_database(tmp_path: Path) -> None:
    def fetch(dest: Path) -> None:
        Path(dest).write_bytes(b"not sqlite at all" * 100)

    snap = Ps5Library(fetch, tmp_path).snapshot()
    assert snap.available is False and "Không đọc được danh sách" in snap.reason


def test_ftp_fetcher_only_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Safety: the only thing sent to the PS5 FTP server is one RETR of app.db (passive mode)."""
    seen: list[str] = []

    class FakeFTP:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def connect(self, host, port, timeout):
            seen.append(f"connect {host}:{port}")

        def login(self):
            seen.append("login")

        def set_pasv(self, value):
            seen.append(f"pasv {value}")

        def retrbinary(self, cmd, callback):
            seen.append(cmd)
            callback(b"abc")

        def __getattr__(self, name):  # storbinary, delete, rename, sendcmd… must never be used
            raise AssertionError(f"ftp.{name} must not be called")

    monkeypatch.setattr(ps5library.ftplib, "FTP", FakeFTP)
    dest = tmp_path / "x.db"
    ftp_fetcher("192.168.13.2", 2121)(dest)
    assert seen == ["connect 192.168.13.2:2121", "login", "pasv True", "RETR /system_data/priv/mms/app.db"]
    assert dest.read_bytes() == b"abc"


def test_ftp_fetcher_refuses_huge_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeFTP:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def connect(self, *a, **k):
            pass

        def login(self):
            pass

        def set_pasv(self, value):
            pass

        def retrbinary(self, cmd, callback):
            callback(b"x" * (ps5library.MAX_DB_BYTES + 1))

    monkeypatch.setattr(ps5library.ftplib, "FTP", FakeFTP)
    with pytest.raises(ValueError):
        ftp_fetcher("192.168.13.2", 2121)(tmp_path / "x.db")


# ---------------------------------------------------------------- config / services / API


def test_config_library_defaults_and_overrides(tmp_path: Path, raw_config) -> None:
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert cfg.ps5.library_check is True and cfg.ps5.ftp_port == 2121
    raw_config["ps5"].update({"library_check": False, "ftp_port": 2122})
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert cfg.ps5.library_check is False and cfg.ps5.ftp_port == 2122
    raw_config["ps5"]["ftp_port"] = 70000
    with pytest.raises(ConfigError):
        parse_config(raw_config, base_dir=tmp_path)


def test_library_disabled_in_config(tmp_path: Path, raw_config) -> None:
    raw_config["ps5"]["library_check"] = False
    cfg = parse_config(raw_config, base_dir=tmp_path)
    cfg.ensure_dirs()
    s = build_services(cfg, "192.168.1.10", with_watcher=False)
    assert s.library is None and s.ps5_library() is DISABLED


@pytest.fixture
def services(config: Config) -> Services:
    config.ensure_dirs()
    s = build_services(config, pkg_host="192.168.1.10", with_watcher=False)
    s.library = Ps5Library(FakeFetch(), config.paths.data_dir / "tmp")  # never touch the network
    return s


def test_api_library(services: Services) -> None:
    body = client_for(services).get("/api/ps5/library").json()
    assert body["available"] is True and body["count"] == 2
    assert body["titles"]["CUSA15841"]["name"] == "7th Sector"


def test_api_library_never_500(services: Services) -> None:
    class Boom:
        def snapshot(self, *, refresh=False):
            raise RuntimeError("bug")

    services.library = Boom()
    body = client_for(services).get("/api/ps5/library?refresh=true").json()
    assert body["available"] is False and body["reason"]


def _sent(services: Services, name: str = "a.pkg") -> int:
    pid = add_pkg(services, name)
    for st in (S.QUEUED, S.SENDING, S.SENT):
        services.catalog.set_status(pid, st)
    return pid


@pytest.fixture
def fake_trash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "recycle"
    bin_dir.mkdir()
    monkeypatch.setattr(routes, "send_to_trash", lambda p: Path(p).rename(bin_dir / Path(p).name))
    return bin_dir


def test_delete_file_sends_to_trash_and_drops_row(services: Services, fake_trash: Path) -> None:
    pid = _sent(services)
    size = services.catalog.get(pid).file_size
    resp = client_for(services).post(f"/api/packages/{pid}/delete-file")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"deleted": pid, "file_name": "a.pkg", "freed_bytes": size}
    assert (fake_trash / "a.pkg").exists() and not (services.config.paths.inbox_dir / "a.pkg").exists()
    assert services.catalog.get(pid) is None
    assert any("Thùng rác" in e.message for e in services.catalog.list_logs(10))


def test_delete_file_refused_unless_installed(services: Services, fake_trash: Path) -> None:
    pid = add_pkg(services, "a.pkg")  # PARSED: never sent to the PS5
    resp = client_for(services).post(f"/api/packages/{pid}/delete-file")
    assert resp.status_code == 409 and resp.json()["code"] == "invalid_state"
    assert (services.config.paths.inbox_dir / "a.pkg").exists()


def test_delete_file_refused_while_ps5_downloading(services: Services, fake_trash: Path) -> None:
    pid = _sent(services)
    pkg = services.catalog.get(pid)
    services.downloads.stream_started(pkg.token, pkg.file_size)
    resp = client_for(services).post(f"/api/packages/{pid}/delete-file")
    assert resp.status_code == 409 and resp.json()["code"] == "busy"
    assert pkg.path.exists()


def test_delete_file_refused_outside_inbox(services: Services, fake_trash: Path, tmp_path: Path) -> None:
    pid = _sent(services)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    moved = outside / "a.pkg"
    services.catalog.get(pid).path.rename(moved)
    services.catalog.relocate(pid, moved)
    resp = client_for(services).post(f"/api/packages/{pid}/delete-file")
    assert resp.status_code == 409 and resp.json()["code"] == "outside_inbox"
    assert moved.exists()


def test_delete_file_missing_and_trash_failure(services: Services, monkeypatch: pytest.MonkeyPatch) -> None:
    pid = _sent(services)

    def refuse(p):
        raise TrashError("Đã hủy — file vẫn còn nguyên")

    monkeypatch.setattr(routes, "send_to_trash", refuse)
    resp = client_for(services).post(f"/api/packages/{pid}/delete-file")
    assert resp.status_code == 409 and resp.json()["code"] == "trash_failed"
    assert services.catalog.get(pid) is not None  # nothing removed when the file is still there

    services.catalog.get(pid).path.unlink()
    resp = client_for(services).post(f"/api/packages/{pid}/delete-file")
    assert resp.status_code == 409 and resp.json()["code"] == "file_missing"


def test_send_to_trash_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TrashError):
        send_to_trash(tmp_path / "nope.pkg")


# ---------------------------------------------------------------- UI wording


def test_ui_hide_wording_and_new_actions() -> None:
    js = (Path(routes.__file__).parents[1] / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'text: "Gỡ"' not in js  # "Gỡ" read like "uninstall from the PS5"
    assert "Ẩn khỏi danh sách" in js and "Xóa file trên PC" in js and "Đã có trên PS5" in js
    assert "/delete-file" in js and "/api/ps5/library" in js

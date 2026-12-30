"""Regression tests for the fixes made after the T8 cross-review (report removed 2026-12-30; see git history).

Each test names the review item it covers.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from ps5hub.api import routes
from ps5hub.catalog import Catalog, DuplicatePackage
from ps5hub.config import parse_config
from ps5hub.dpi import DpiProtocolError, DpiUnavailable
from ps5hub.dpi.v1 import DpiV1Client
from ps5hub.install_queue import QueueSnapshot
from ps5hub.main import create_ui_app
from ps5hub.models import InvalidTransition, PackageStatus, PkgInfo, PkgKind
from ps5hub.pkg import parse_pkg
from ps5hub.server.pkg_server import build_download_url, create_pkg_app
from ps5hub.services import build_services
from ps5hub.watcher import InboxWatcher
from tests.pkgbuilder import TINY_PNG, PkgSpec, build_pkg, default_sfo
from tests.test_dpi import fake_v1  # noqa: F401  (fixture)
from tests.test_inspect_tool import run_tool
from tests.test_install_queue import add, catalog, dpi, make_queue, wait_for  # noqa: F401  (fixtures)
from tools.inspect_pkg import icon_file_name
from tools.send_to_ps5 import inbox_name, send_file

S = PackageStatus
LOCAL = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- SEC-01 inspect_pkg --icon-out


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (("UP0000-CUSA12345_00-TESTGAME00000000",), "UP0000-CUSA12345_00-TESTGAME00000000.png"),
        (("../../evil",), "evil.png"),
        (("..\\..\\Windows\\x",), "Windows_x.png"),
        (("C:evil",), "C_evil.png"),
        (("", None, "fallback"), "fallback.png"),
        (("..", "/", ""), "icon.png"),
    ],
)
def test_icon_file_name_is_safe(values: tuple, expected: str) -> None:
    assert icon_file_name(*values) == expected


def test_inspect_icon_out_cannot_escape(tmp_path: Path) -> None:
    p = tmp_path / "g.pkg"
    p.write_bytes(build_pkg(PkgSpec.game(content_id="../../../pwned_icon")))
    icons = tmp_path / "a" / "b" / "icons"
    code, out = run_tool(str(p), "--icon-out", str(icons))
    assert code == 0, out
    saved = Path(out["icon_saved"])
    assert saved.parent == icons.resolve()
    assert saved.read_bytes() == TINY_PNG
    assert [f.name for f in tmp_path.rglob("*.png")] == [saved.name]


# ---------------------------------------------------------------- MIN-05 control chars in metadata


def test_control_chars_removed_from_metadata(tmp_path: Path) -> None:
    p = tmp_path / "g.pkg"
    sfo = default_sfo(TITLE="Fake\r\n2026-01-01 INFO forged line\x00tail")
    p.write_bytes(build_pkg(PkgSpec.game(sfo=sfo)))
    info = parse_pkg(p)
    assert "\n" not in info.title and "\r" not in info.title
    assert info.title.startswith("Fake 2026-01-01 INFO forged line")


# ---------------------------------------------------------------- MIN-01 duplicates without CONTENT_ID


def _info(**kw: Any) -> PkgInfo:
    base = dict(
        content_id="",
        title_id="HBRW00001",
        title="Homebrew",
        app_ver="01.00",
        version="01.00",
        category="gd",
        pkg_kind=PkgKind.BASE,
        system_ver=0,
        file_size=1,
        declared_size=1,
        icon_png=None,
    )
    base.update(kw)
    return PkgInfo(**base)


def test_empty_content_id_is_not_a_duplicate_of_other_titles(tmp_path: Path) -> None:
    c = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    c.init_schema()
    ids = []
    for name in ("a", "b", "c"):
        f = tmp_path / f"{name}.pkg"
        f.write_bytes(b"x")
        ids.append(c.add_file(f).id)
    c.set_parsed(ids[0], _info(title_id="HBRW00001"))
    c.set_parsed(ids[1], _info(title_id="HBRW00002"))  # different homebrew: fine
    with pytest.raises(DuplicatePackage):
        c.set_parsed(ids[2], _info(title_id="HBRW00001"))  # same title/kind/version: duplicate


# ---------------------------------------------------------------- SAFE-01 min gap measured after the reply


def test_min_gap_counts_from_end_of_slow_submit(catalog, tmp_path, dpi, make_queue) -> None:
    dpi.delay = 0.3  # DPI answers slower than the gap
    ids = [add(catalog, tmp_path, title_id=f"CUSB{i:05d}") for i in range(2)]
    q = make_queue(min_gap_seconds=0.25)
    starts: list[float] = []
    ends: list[float] = []
    real = dpi.submit_install

    def stamped(url):
        starts.append(time.monotonic())
        try:
            return real(url)
        finally:
            ends.append(time.monotonic())

    dpi.submit_install = stamped
    for i in ids:
        q.enqueue(i)
    q.start()
    wait_for(lambda: len(ends) == 2)
    assert starts[1] - ends[0] >= 0.24


# ---------------------------------------------------------------- COR-02 enqueue / cancel


def test_cancel_failed_package_is_refused_and_keeps_error(catalog, tmp_path, make_queue) -> None:
    pid = add(catalog, tmp_path)
    catalog.set_status(pid, S.QUEUED)
    catalog.set_status(pid, S.SENDING)
    catalog.set_status(pid, S.FAILED, "DPI từ chối (res=2)")
    q = make_queue()
    with pytest.raises(InvalidTransition):
        q.cancel(pid)
    pkg = catalog.get(pid)
    assert pkg.status is S.FAILED and pkg.error == "DPI từ chối (res=2)"


def test_cancel_parsed_package_is_refused(catalog, tmp_path, make_queue) -> None:
    pid = add(catalog, tmp_path)
    with pytest.raises(InvalidTransition):
        make_queue().cancel(pid)


def test_enqueue_cancel_race_keeps_queue_and_db_consistent(catalog, tmp_path, make_queue) -> None:
    pid = add(catalog, tmp_path)
    q = make_queue()  # worker not started: nothing is sent, only bookkeeping races
    stop = time.monotonic() + 1.0

    def spam(fn):
        while time.monotonic() < stop:
            try:
                fn(pid)
            except InvalidTransition:
                pass

    threads = [threading.Thread(target=spam, args=(fn,)) for fn in (q.enqueue, q.cancel, q.enqueue, q.cancel)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    pending = q.snapshot().pending_package_ids
    if catalog.get(pid).status is S.QUEUED:
        assert pending == [pid]
    else:
        assert catalog.get(pid).status is S.PARSED and pending == []


# ---------------------------------------------------------------- SAFE-02 DPI v1 total deadline


def test_v1_trickling_reply_respects_total_deadline(fake_v1) -> None:  # noqa: F811
    done = threading.Event()

    def trickle(conn, data):
        conn.sendall(b'{"res"')
        while not done.is_set():
            conn.sendall(b" ")
            time.sleep(0.1)

    srv = fake_v1(trickle)
    t0 = time.monotonic()
    try:
        # partial reply at the deadline → protocol error; neither outcome is ever retried
        with pytest.raises((DpiUnavailable, DpiProtocolError)) as exc:
            DpiV1Client("127.0.0.1", srv.port, 0.6).submit_install("http://192.168.1.10:8800/pkg/x")
    finally:
        done.set()
    assert time.monotonic() - t0 < 2.0
    assert getattr(exc.value, "sent", True) is True


# ---------------------------------------------------------------- SAFE-03 no ping while sending


class _CountingDpi:
    def __init__(self) -> None:
        self.pings = 0

    def ping(self) -> bool:
        self.pings += 1
        return True


class _BusyQueue:
    def __init__(self) -> None:
        self.current: int | None = 7

    def snapshot(self) -> QueueSnapshot:
        return QueueSnapshot(True, False, None, self.current, [])


def test_status_ping_skipped_while_sending(config) -> None:
    config.ensure_dirs()
    s = build_services(config, pkg_host="192.168.1.10", with_watcher=False)
    s.dpi = _CountingDpi()
    s.queue = _BusyQueue()
    assert s.ping_ps5() is True
    assert s.dpi.pings == 0  # no extra connection to DPI while a command is in flight
    s.queue.current = None
    assert s.ping_ps5() is True
    assert s.ping_ps5() is True
    assert s.dpi.pings == 1  # cached


def test_ui_status_poll_is_slow() -> None:
    js = (ROOT / "ps5hub" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "const STATUS_POLL_MS = 15000;" in js


# ---------------------------------------------------------------- SAFE-04 IPv6 spelling / URL


def test_ipv6_addresses_are_canonical(tmp_path: Path, raw_config: dict[str, Any]) -> None:
    raw_config["ps5"]["ip"] = "fd00:0:0:0::0001"
    raw_config["pkg_server"]["bind_host"] = "fd00::000a"
    raw_config["pkg_server"]["allowed_ips"] = ["FD00::0002"]
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert cfg.ps5.ip == "fd00::1"
    assert cfg.pkg_server.bind_host == "fd00::a"
    assert cfg.pkg_server.allowed_ips == ("fd00::1", "fd00::2")
    assert cfg.pkg_server.is_allowed("fd00::1")
    assert cfg.pkg_server.is_allowed("FD00:0::0001")


def test_download_url_brackets_ipv6() -> None:
    assert build_download_url("fd00::a", 8800, "tok") == "http://[fd00::a]:8800/pkg/tok"
    assert build_download_url("192.168.1.10", 8800, "tok") == "http://192.168.1.10:8800/pkg/tok"


# ---------------------------------------------------------------- SEC-02 upload free-space checks


@pytest.fixture
def services(config):
    config.ensure_dirs()
    return build_services(config, pkg_host="192.168.1.10", with_watcher=False)


def _client(services) -> TestClient:
    return TestClient(create_ui_app(services.config, services), base_url=LOCAL)


def test_upload_counts_space_reserved_by_running_uploads(services, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10**12, 0, 10**10))
    monkeypatch.setitem(routes._upload_reservations, -1, 10**10)  # another 10 GB upload in progress
    resp = _client(services).post("/api/upload?name=a.pkg", content=b"abc")
    assert resp.status_code == 507
    assert list(services.config.paths.inbox_dir.iterdir()) == []


def test_upload_without_length_stops_when_disk_fills(services, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def usage(p):
        calls["n"] += 1
        free = 10**10 if calls["n"] == 1 else 10  # plenty at start, then the disk fills up
        return shutil._ntuple_diskusage(10**12, 0, free)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    monkeypatch.setattr(routes, "UPLOAD_BUFFER", 1024)
    monkeypatch.setattr(routes, "DISK_CHECK_EVERY", 4096)

    def gen():  # generator body → chunked, no Content-Length
        for _ in range(64):
            yield b"\x7fCNT" + b"\x00" * 1020

    resp = _client(services).post("/api/upload?name=a.pkg", content=gen())
    assert resp.status_code == 507
    assert resp.json()["code"] == "disk_full"
    assert list(services.config.paths.inbox_dir.iterdir()) == []
    assert routes._upload_reservations == {}


def test_ui_uploads_one_file_at_a_time() -> None:
    js = (ROOT / "ps5hub" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function pumpUploads()" in js
    assert 'status: "waiting"' in js


# ---------------------------------------------------------------- SEC-03 / MIN-03 CSRF guard


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Referer": "http://evil.example/page"},
        {"Origin": "null"},
        {"Origin": LOCAL, "Referer": "http://evil.example/"},
    ],
)
def test_guard_blocks_cross_site_writes(config, headers: dict[str, str]) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    assert client.post("/health", headers=headers).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Sec-Fetch-Site": "same-origin", "Origin": LOCAL, "Referer": LOCAL + "/"},
        {"Sec-Fetch-Site": "none"},
    ],
)
def test_guard_allows_own_ui_writes(config, headers: dict[str, str]) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    assert client.post("/health", headers=headers).status_code == 405  # past the guard; GET-only route


def test_guard_allows_cross_site_reads_of_static_page(config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    assert client.get("/health", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_ui_websocket_from_other_origin_closed_by_guard(config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}):
            pass
    assert exc.value.code == 1008


def test_pkg_server_never_accepts_websockets(config) -> None:
    client = TestClient(create_pkg_app(config, resolve_token=lambda t: None), client=("192.168.1.50", 1))
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/pkg/x"):
            pass
    assert exc.value.code == 1008


# ---------------------------------------------------------------- COR-01 Send To


@pytest.mark.parametrize(
    ("name", "expected"),
    [("game.pkg", "game.pkg"), (".game.pkg", "game.pkg"), ("~$game.pkg", "game.pkg"), ("..~$.x.pkg", "x.pkg"), (".pkg", "game.pkg")],
)
def test_send_to_inbox_name_visible_to_watcher(name: str, expected: str) -> None:
    assert inbox_name(name) == expected


def _src(tmp_path: Path, name: str, data: bytes) -> Path:
    d = tmp_path / "src"
    d.mkdir(exist_ok=True)
    p = d / name
    p.write_bytes(data)
    return p


def test_send_to_same_size_other_content_is_not_skipped(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "update.pkg").write_bytes(b"A" * 1000)
    msg = send_file(_src(tmp_path, "update.pkg", b"B" * 1000), inbox, force_copy=True)
    assert "update (2).pkg" in msg
    assert (inbox / "update (2).pkg").read_bytes() == b"B" * 1000


def test_send_to_same_content_copy_is_skipped(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "game.pkg").write_bytes(b"C" * 3000)
    msg = send_file(_src(tmp_path, "game.pkg", b"C" * 3000), inbox, force_copy=True)
    assert "bỏ qua" in msg
    assert sorted(p.name for p in inbox.iterdir()) == ["game.pkg"]


def test_send_to_leaves_other_temp_files_alone(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    other = inbox / "game.pkg.part"  # web upload of the same name in progress
    other.write_bytes(b"in progress")
    send_file(_src(tmp_path, "game.pkg", b"data"), inbox, force_copy=True)
    assert other.read_bytes() == b"in progress"
    assert (inbox / "game.pkg").read_bytes() == b"data"


def test_send_to_checks_free_space_before_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(100, 99, 1))
    with pytest.raises(ValueError, match="không đủ chỗ"):
        send_file(_src(tmp_path, "game.pkg", b"data"), inbox, force_copy=True)
    assert list(inbox.iterdir()) == []


# ---------------------------------------------------------------- COR-03 watcher case-insensitive


@pytest.mark.skipif(os.name != "nt", reason="Windows file names are case-insensitive")
def test_watcher_case_rename_is_not_a_removal(tmp_path: Path) -> None:
    ready: list[str] = []
    removed: list[str] = []
    clock = {"t": 0.0}
    w = InboxWatcher(
        tmp_path,
        on_ready=lambda p: ready.append(p.name),
        on_removed=lambda p: removed.append(p.name),
        stable_seconds=5,
        clock=lambda: clock["t"],
        lock_check=lambda p: False,
    )
    (tmp_path / "game.pkg").write_bytes(b"1")
    w.scan_once()
    clock["t"] = 5
    w.scan_once()
    assert ready == ["game.pkg"]
    os.rename(tmp_path / "game.pkg", tmp_path / "Game.pkg")
    w.scan_once()
    clock["t"] = 20
    w.scan_once()
    assert removed == []
    assert ready == ["game.pkg"]
    (tmp_path / "Game.pkg").unlink()
    w.scan_once()
    assert removed == ["Game.pkg"]


# ---------------------------------------------------------------- MIN-06 run.bat


def test_run_bat_stops_before_browser_on_config_error() -> None:
    bat = (ROOT / "run.bat").read_text(encoding="utf-8")
    check = bat.index("if errorlevel 1")
    assert check < bat.index("start http://")
    assert "exit /b 2" in bat[check:bat.index("start http://")]


# ---------------------------------------------------------------- T8c NEW-01 / NEW-02 upload (raw ASGI)


def _upload_scope(name: str, length: int | None) -> dict:
    headers = [(b"host", b"127.0.0.1:8000"), (b"content-type", b"application/octet-stream")]
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/upload",
        "raw_path": b"/api/upload",
        "root_path": "",
        "query_string": f"name={name}".encode(),
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }


class _SlowBody:
    """ASGI receive(): one chunk, then nothing until released (a big upload still in flight)."""

    def __init__(self) -> None:
        self.first = True
        self.release = anyio.Event()

    async def __call__(self) -> dict:
        if self.first:
            self.first = False
            return {"type": "http.request", "body": b"\x7fCNT" + b"x" * 6, "more_body": True}
        await self.release.wait()
        return {"type": "http.disconnect"}


async def _call(app, scope: dict, receive) -> int:
    status = {"code": 0}

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            status["code"] = message["status"]

    try:
        await app(scope, receive, send)
    except Exception:  # e.g. ClientDisconnect once the fake body ends: the request got past the checks
        return -1
    return status["code"]


def test_parallel_uploads_cannot_both_pass_free_space_check(services, monkeypatch: pytest.MonkeyPatch) -> None:
    """NEW-01: 2 × 40 GB on 50 GB free — the second must be refused even though the first is
    still inside `await part.open()` when the second checks."""
    gb = 1024**3
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10**13, 0, 50 * gb))
    real_open = Path.open

    def slow_open(self, *a, **kw):  # widen the window the race needs
        time.sleep(0.2)
        return real_open(self, *a, **kw)

    monkeypatch.setattr(Path, "open", slow_open)
    app = create_ui_app(services.config, services)
    codes: dict[str, int] = {}

    async def main() -> None:
        first = _SlowBody()
        async with anyio.create_task_group() as tg:

            async def run(name: str, body) -> None:
                codes[name] = await _call(app, _upload_scope(name, 40 * gb), body)

            tg.start_soon(run, "a.pkg", first)
            await anyio.sleep(0.05)  # first request is now waiting in part.open()
            second = _SlowBody()
            second.release.set()
            await run("b.pkg", second)
            first.release.set()

    anyio.run(main)
    assert codes["b.pkg"] == 507
    assert routes._upload_reservations == {}


def test_cancelled_upload_removes_part_file(services) -> None:
    """NEW-02: the request task is cancelled mid-upload (tab closed, server stopping):
    the .part file must still be closed and deleted, or every retry answers 409."""
    app = create_ui_app(services.config, services)
    inbox = services.config.paths.inbox_dir

    async def main() -> None:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_call, app, _upload_scope("c.pkg", 10**9), _SlowBody())
            with anyio.fail_after(5):
                while not (inbox / "c.pkg.part").exists():
                    await anyio.sleep(0.01)
            await anyio.sleep(0.05)
            tg.cancel_scope.cancel()

    anyio.run(main)
    assert not (inbox / "c.pkg.part").exists()
    assert routes._upload_reservations == {}
    assert _client(services).post("/api/upload?name=c.pkg", content=b"\x7fCNTretry").status_code == 200


# ---------------------------------------------------------------- T8c NEW-03 / NEW-04 / NEW-05


@pytest.mark.parametrize("cid", ["CON", "nul", "Com1", "LPT9.x", "aux"])
def test_icon_file_name_skips_windows_device_names(cid: str) -> None:
    assert icon_file_name(cid, "CUSA12345") == "CUSA12345.png"
    assert icon_file_name(cid) == "icon.png"


def test_ui_upload_start_errors_do_not_block_queue() -> None:
    js = (ROOT / "ps5hub" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    body = js[js.index("function uploadOne(item)") : js.index("function failUploadStart(")]
    assert body.count("failUploadStart(item, err)") == 2  # open() and send() are both guarded
    assert "finishUpload(item);" in js[js.index("function failUploadStart(") :]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://127.0.0.1:3000"},  # other local app, browser without Sec-Fetch-Site
        {"Origin": "http://localhost"},  # port 80
        {"Referer": "http://127.0.0.1:3000/page"},
        {"Origin": "http://127.0.0.1:notaport"},
    ],
)
def test_guard_blocks_other_local_ports(config, headers: dict[str, str]) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    assert client.post("/health", headers=headers).status_code == 403


def test_guard_allows_localhost_alias_on_same_port(config) -> None:
    client = TestClient(create_ui_app(config), base_url="http://localhost:8000")
    assert client.post("/health", headers={"Origin": "http://localhost:8000"}).status_code == 405


def test_check_config_resolves_pc_lan_ip(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    from ps5hub.main import main

    cfg = tmp_path / "config.toml"
    cfg.write_text('[ps5]\nip = "127.0.0.1"\n[ui]\nport = 18001\n[pkg_server]\nport = 18801\n', encoding="utf-8")
    main(["--config", str(cfg), "--check-config"])
    assert "PS5 tải file từ 127.0.0.1" in capsys.readouterr().out


# ---------------------------------------------------------------- T0: URL sent to DPI ends in .pkg


@pytest.mark.parametrize(
    ("name", "expected"),
    [("PS5-Xplorer.pkg", "PS5-Xplorer.pkg"), ("My Game (v1.05).PKG", "My_Game_v1.05.pkg"), ("Trò chơi.pkg", "Tr_ch_i.pkg"), ("..pkg", "game.pkg")],
)
def test_download_name_is_ascii_and_ends_in_pkg(name: str, expected: str) -> None:
    from ps5hub.server.pkg_server import download_name

    assert download_name(name) == expected


def test_install_url_ends_with_pkg_name_and_is_served(services) -> None:
    p = services.config.paths.inbox_dir / "My Game.pkg"
    p.write_bytes(build_pkg(PkgSpec.game()))
    services.ingestor.handle_ready(p)
    pkg = services.catalog.get_by_path(p)
    url = services.url_for_token(pkg.token)
    assert url == f"http://192.168.1.10:8800/pkg/{pkg.token}/My_Game.pkg"
    client = TestClient(create_pkg_app(services.config, services.resolve_token), client=("192.168.1.50", 1))
    resp = client.get(url.split(":8800", 1)[1])
    assert resp.status_code == 200 and resp.content == p.read_bytes()

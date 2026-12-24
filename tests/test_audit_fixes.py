"""Regression tests for the E2E audit of 2026-12-14 (v0.3.2).

A1 Route to the PS5 changed after startup (app opened with the LAN cable unplugged → pkg server on the Wi-Fi IP):
   nothing is sent, the queue pauses with the reason.
A2 Windows Firewall / "Public" network: warnings for the UI, and a DPI failure where the PS5 never fetched a
   byte now says so (PS5 logs InstallByPackage 0x80431068).
A3 Update/DLC enqueued while its base is in the catalog but not sent → needs confirmation (it used to reach
   the PS5 before the base when the queue was idle).
A4 A failed base pauses the queue when update/DLC of the same title are still pending.
A5 Upload refuses a native PS5 pkg (\\x7fFIH) / non-pkg from its first bytes.
A6 Closing the app while the PS5 is downloading: servers stop within seconds, thread really ends.
"""

from __future__ import annotations

import http.client
import socket
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ps5hub import desktop, netdiag
from ps5hub.api import routes
from ps5hub.catalog import Catalog
from ps5hub.config import parse_config
from ps5hub.dpi import DpiUnavailable
from ps5hub.install_queue import InstallQueue, MissingBase
from ps5hub.install_queue import core as queue_core
from ps5hub.main import GRACEFUL_SHUTDOWN_SECONDS, create_ui_app
from ps5hub.models import PackageStatus, PkgInfo, PkgKind, SubmitResult
from ps5hub.server.downloads import DownloadTracker
from ps5hub.services import Services, build_services
from tests.pkgbuilder import PkgSpec, build_pkg, default_sfo

S = PackageStatus
LOCAL = "http://127.0.0.1:8000"


# ---------------------------------------------------------------- helpers


def _catalog(tmp_path: Path) -> Catalog:
    c = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    c.init_schema()
    return c


_n = [0]


def _add(catalog: Catalog, tmp_path: Path, kind: PkgKind = PkgKind.BASE, title_id: str = "CUSA10001") -> int:
    _n[0] += 1
    p = tmp_path / f"a{_n[0]}.pkg"
    p.write_bytes(b"x")
    pkg = catalog.add_file(p)
    catalog.set_parsed(
        pkg.id,
        PkgInfo(
            content_id=f"UP0000-{title_id}_00-AUDIT{_n[0]:011d}",
            title_id=title_id,
            title="Audit",
            app_ver="01.00" if kind is PkgKind.BASE else "01.05",
            version="01.00",
            category={PkgKind.BASE: "gd", PkgKind.UPDATE: "gp", PkgKind.DLC: "ac"}[kind],
            pkg_kind=kind,
            system_ver=0,
            file_size=1,
            declared_size=1,
            icon_png=None,
        ),
    )
    return pkg.id


def _wait(cond, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "timeout"
        time.sleep(0.01)


class _Dpi:
    timeout = 1.0

    def __init__(self, outcome: object = None) -> None:
        self.outcome = outcome
        self.submitted: list[str] = []

    def ping(self) -> bool:
        return True

    def submit_install(self, url: str, keep_waiting=None) -> SubmitResult:
        self.submitted.append(url)
        outcome = self.outcome or SubmitResult(True, "ok", '{"res":"0"}')
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _queue(catalog: Catalog, dpi: _Dpi, **kw: Any) -> InstallQueue:
    return InstallQueue(catalog, dpi, url_for_token=lambda t: f"http://pc/pkg/{t}", min_gap_seconds=0, **kw)


# ---------------------------------------------------------------- A1 route


def test_route_problem_same_ip_is_fine() -> None:
    assert netdiag.route_problem("192.168.13.1", "192.168.13.2", resolve=lambda ip: "192.168.13.1") is None


def test_route_problem_when_route_moved_to_wifi() -> None:
    msg = netdiag.route_problem("192.168.13.1", "192.168.13.2", resolve=lambda ip: "192.168.61.5")
    assert msg is not None and "192.168.61.5" in msg and "192.168.13.1" in msg and "mở lại" in msg


def test_route_problem_without_route() -> None:
    def fail(ip: str) -> str:
        raise OSError("network unreachable")

    assert "dây LAN" in netdiag.route_problem("192.168.13.1", "192.168.13.2", resolve=fail)


def test_preflight_problem_sends_nothing_and_pauses(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    dpi = _Dpi()
    problem = {"msg": "Đường mạng tới PS5 đã đổi"}
    q = _queue(catalog, dpi, preflight=lambda: problem["msg"])
    q.start()
    try:
        a = _add(catalog, tmp_path)
        q.enqueue(a)
        _wait(lambda: q.snapshot().paused)
        snap = q.snapshot()
        assert snap.pause_reason == "Đường mạng tới PS5 đã đổi"
        assert snap.pending_package_ids == [a] and catalog.get(a).status is S.QUEUED
        assert dpi.submitted == []
        problem["msg"] = None  # cable plugged back + app restarted → route OK
        q.resume()
        _wait(lambda: catalog.get(a).status is S.SENT)
        assert len(dpi.submitted) == 1
    finally:
        q.stop()


def test_services_check_route_before_sending(tmp_path: Path, raw_config: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    import ps5hub.services as services_mod

    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(services_mod, "route_problem", lambda host, ps5: seen.append((host, ps5)) or "x")
    raw_config["ps5"]["dpi_mode"] = "v1"
    raw_config["pkg_server"]["bind_host"] = "auto"
    s = build_services(parse_config(raw_config, base_dir=tmp_path), "192.168.1.10", with_watcher=False)
    assert s.queue.preflight() == "x"
    assert seen == [("192.168.1.10", "192.168.1.50")]
    # an IP pinned by the user (bind_host) is trusted: no route check that could block every install
    raw_config["pkg_server"]["bind_host"] = "192.168.1.10"
    pinned = build_services(parse_config(raw_config, base_dir=tmp_path / "b"), "192.168.1.10", with_watcher=False)
    assert pinned.queue.preflight is None


# ---------------------------------------------------------------- A2 firewall / Public


PROFILES = [
    {"name": "Domain", "enabled": "True", "allow": "NotConfigured"},
    {"name": "Private", "enabled": "True", "allow": "True"},
    {"name": "Public", "enabled": "True", "allow": "False"},
]


def test_analyze_public_blocks_inbound() -> None:
    raw = {"alias": "Ethernet 2", "prefix": 24, "category": "Public", "profiles": PROFILES}
    [w] = netdiag.analyze(raw, "192.168.13.1", "192.168.13.2")
    assert "Ethernet 2" in w and "AllowInboundRules = False" in w and "0x80431068" in w and "Bước 4" in w


def test_analyze_private_ok() -> None:
    raw = {"alias": "Ethernet 2", "prefix": 24, "category": "Private", "profiles": PROFILES}
    assert netdiag.analyze(raw, "192.168.13.1", "192.168.13.2") == []


def test_analyze_public_allowing_rules_is_soft_warning() -> None:
    profiles = [dict(p, allow="NotConfigured") for p in PROFILES]
    raw = {"alias": "Ethernet 2", "prefix": 24, "category": "Public", "profiles": profiles}
    [w] = netdiag.analyze(raw, "192.168.13.1", "192.168.13.2")
    assert "Public" in w and "Bước 4" in w


def test_analyze_wrong_adapter_reports_subnet_only() -> None:
    """App opened with the cable unplugged: pkg server on Wi-Fi. Firewall advice for Wi-Fi would be wrong."""
    raw = {"alias": "Wi-Fi 2", "prefix": 24, "category": "Public", "profiles": PROFILES}
    [w] = netdiag.analyze(raw, "192.168.61.5", "192.168.13.2")
    assert "không cùng mạng" in w and "Wi-Fi 2" in w


def test_analyze_ip_gone_and_unknown() -> None:
    assert "không còn" in netdiag.analyze({"profiles": PROFILES}, "192.168.13.1", "192.168.13.2")[0]
    assert netdiag.analyze(None, "192.168.13.1", "192.168.13.2") == []


def test_diagnostics_cached_and_include_route(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    now = [100.0]
    monkeypatch.setattr(netdiag, "route_problem", lambda host, ps5: "route!")
    d = netdiag.NetworkDiagnostics(
        "192.168.13.1",
        "192.168.13.2",
        collect=lambda host: calls.append(host) or {"alias": "Ethernet 2", "prefix": 24, "category": "Public", "profiles": PROFILES},
        clock=lambda: now[0],
    )
    assert d.warnings() == ["route!"]  # first call: Windows check started in the background
    _wait(lambda: d._checked_at is not None)
    assert len(d.warnings()) == 2 and len(calls) == 1  # cached
    now[0] += netdiag.REFRESH_MIN_SECONDS + 0.1
    d.warnings()  # younger than CACHE_SECONDS: still cached
    assert len(calls) == 1
    d.warnings(refresh=True)  # "Kiểm tra lại" may refresh after REFRESH_MIN_SECONDS
    _wait(lambda: len(calls) == 2)


def test_collect_windows_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("powershell", 1)

    monkeypatch.setattr(netdiag.os, "name", "nt")
    monkeypatch.setattr(netdiag.subprocess, "run", boom)
    assert netdiag.collect_windows("192.168.13.1") is None


def test_never_fetched_timeout_explains_firewall(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    dpi = _Dpi(DpiUnavailable("DPI v2 không trả lời sau 10 giây (lệnh có thể đã được nhận)", sent=True))
    q = _queue(catalog, dpi, downloads=DownloadTracker())
    q.start()
    try:
        a = _add(catalog, tmp_path)
        q.enqueue(a)
        _wait(lambda: catalog.get(a).status is S.FAILED)
        err = catalog.get(a).error
        assert err.startswith("DPI v2 không trả lời sau 10 giây") and "chưa tải byte nào" in err and "Firewall" in err
        assert q.snapshot().pause_reason == queue_core.NO_DOWNLOAD_PAUSE
        assert len(dpi.submitted) == 1  # never retried
    finally:
        q.stop()


def test_never_fetched_refusal_explains_firewall(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    q = _queue(catalog, _Dpi(SubmitResult(False, "DPI v2 từ chối (res=80990001)", '{"res":"80990001"}')), downloads=DownloadTracker())
    q.start()
    try:
        a = _add(catalog, tmp_path)
        q.enqueue(a)
        _wait(lambda: catalog.get(a).status is S.FAILED)
        assert "res=80990001" in catalog.get(a).error and "chưa tải byte nào" in catalog.get(a).error
    finally:
        q.stop()


def test_ps5_status_reports_network_warnings(tmp_path: Path, raw_config: dict) -> None:
    services: Services = build_services(parse_config(raw_config, base_dir=tmp_path), "192.168.1.10", with_watcher=False)

    class Diag:
        def warnings(self, *, refresh: bool = False) -> list[str]:
            return [f"firewall refresh={refresh}"]

    services.netdiag = Diag()
    services.dpi.ping = lambda: True
    client = TestClient(create_ui_app(services.config, services), base_url=LOCAL)
    assert client.get("/api/ps5/status").json()["network_warnings"] == ["firewall refresh=False"]
    assert client.get("/api/ps5/status?refresh=true").json()["network_warnings"] == ["firewall refresh=True"]


# ---------------------------------------------------------------- A3 / A4 ordering


def test_dlc_waits_for_base_that_was_never_sent(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    dpi = _Dpi()
    q = _queue(catalog, dpi)
    q.start()
    try:
        base = _add(catalog, tmp_path)
        dlc = _add(catalog, tmp_path, PkgKind.DLC)
        with pytest.raises(MissingBase) as exc:
            q.enqueue(dlc)  # idle queue: before the fix the DLC was sent at once, before its base
        assert exc.value.base_in_catalog and "chưa được gửi cài" in str(exc.value)
        assert dpi.submitted == []
        q.enqueue(base)  # base queued (or sent) → the DLC may follow without a warning
        q.enqueue(dlc)
        _wait(lambda: catalog.get(dlc).status is S.SENT)
        tokens = [catalog.get(i).token for i in (base, dlc)]
        assert dpi.submitted == [f"http://pc/pkg/{t}" for t in tokens]
    finally:
        q.stop()


def test_api_missing_base_409_when_base_not_sent(tmp_path: Path, raw_config: dict) -> None:
    raw_config["ps5"]["dpi_mode"] = "v1"
    services = build_services(parse_config(raw_config, base_dir=tmp_path), "192.168.1.10", with_watcher=False)
    _add(services.catalog, tmp_path)
    upd = _add(services.catalog, tmp_path, PkgKind.UPDATE)
    client = TestClient(create_ui_app(services.config, services), base_url=LOCAL)
    resp = client.post(f"/api/packages/{upd}/install", json={})
    assert resp.status_code == 409 and resp.json()["code"] == "missing_base"
    assert "chưa được gửi cài" in resp.json()["detail"]
    assert client.post(f"/api/packages/{upd}/install", json={"confirm_missing_base": True}).status_code == 200


def test_failed_base_pauses_before_its_update(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path)
    dpi = _Dpi(SubmitResult(False, "DPI v2 từ chối (res=5)", '{"res":"5"}'))
    q = _queue(catalog, dpi)
    base = _add(catalog, tmp_path)
    upd = _add(catalog, tmp_path, PkgKind.UPDATE)
    q.enqueue(base)
    q.enqueue(upd)
    q.start()
    try:
        _wait(lambda: catalog.get(base).status is S.FAILED)
        _wait(lambda: q.snapshot().paused)
        time.sleep(0.1)
        assert len(dpi.submitted) == 1  # the update was NOT sent after its base failed
        assert catalog.get(upd).status is S.QUEUED
        assert f"#{base}" in q.snapshot().pause_reason
    finally:
        q.stop()


# ---------------------------------------------------------------- A5 upload magic


@pytest.fixture
def upload_client(tmp_path: Path, raw_config: dict) -> tuple[TestClient, Path]:
    services = build_services(parse_config(raw_config, base_dir=tmp_path), "192.168.1.10", with_watcher=False)
    services.config.ensure_dirs()
    return TestClient(create_ui_app(services.config, services), base_url=LOCAL), services.config.paths.inbox_dir


@pytest.mark.parametrize(
    ("body", "code"),
    [(b"\x7fFIH" + b"\x00" * 5000, "ps5_pkg"), (b"PK\x03\x04zipzip", "not_pkg"), (b"\x7f", "not_pkg")],
)
def test_upload_refuses_non_ps4_pkg(upload_client, body: bytes, code: str) -> None:
    client, inbox = upload_client
    resp = client.post("/api/upload?name=FC27Unlock.pkg", content=body)
    assert resp.status_code == 415 and resp.json()["code"] == code
    if code == "ps5_pkg":
        assert "PS5" in resp.json()["detail"] and "PS4" in resp.json()["detail"]
    assert list(inbox.iterdir()) == []  # no .part left behind
    assert routes._upload_reservations == {}


def test_upload_magic_split_across_chunks(upload_client) -> None:
    client, inbox = upload_client

    def gen():
        yield b"\x7fF"
        yield b"IH" + b"\x00" * 100

    assert client.post("/api/upload?name=x.pkg", content=gen()).json()["code"] == "ps5_pkg"
    data = build_pkg(PkgSpec.game())

    def ok():
        yield data[:2]
        yield data[2:]

    assert client.post("/api/upload?name=y.pkg", content=ok()).status_code == 200
    assert (inbox / "y.pkg").read_bytes() == data


def test_ui_checks_pkg_magic_before_upload_and_shows_network_warnings() -> None:
    js = (Path(desktop.__file__).parent / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function readPkgMagic" in js and '"FIH"' in js and '"CNT"' in js
    start = js.index("async function startUploadFiles")
    assert js.index("readPkgMagic(file)", start) < js.index("state.uploads.unshift", start)
    assert "network_warnings" in js


# ---------------------------------------------------------------- A6 shutdown during a download


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_closing_app_during_ps5_download_is_quick(tmp_path: Path, raw_config: dict) -> None:
    raw_config["ui"]["port"] = _free_port()
    raw_config["pkg_server"].update(bind_host="127.0.0.1", port=_free_port())
    raw_config["watcher"]["stable_seconds"] = 0.2
    cfg = parse_config(raw_config, base_dir=tmp_path)
    cfg.ensure_dirs()
    size = 512 * 1024 * 1024  # sparse: header + zeros, never fully downloaded by the slow client
    data = build_pkg(PkgSpec.game(default_sfo(), package_size=size))
    big = cfg.paths.inbox_dir / "big.pkg"
    with big.open("wb") as f:
        f.write(data)
        f.truncate(size)

    server = desktop.ServerThread(cfg, "127.0.0.1")
    server.start()
    assert server.wait_started(20)
    try:
        db = cfg.paths.db_path

        def token() -> str | None:
            with sqlite3.connect(db) as conn:
                row = conn.execute("SELECT token FROM packages WHERE status = 'parsed'").fetchone()
            return row[0] if row else None

        _wait(lambda: token() is not None, timeout=20)
        reading = threading.Event()

        def slow_ps5() -> None:
            c = http.client.HTTPConnection("127.0.0.1", cfg.pkg_server.port, timeout=30)
            c.request("GET", f"/pkg/{token()}")
            r = c.getresponse()
            try:
                while r.read(65536):
                    reading.set()
                    time.sleep(0.05)
            except OSError:
                pass

        threading.Thread(target=slow_ps5, daemon=True).start()
        assert reading.wait(10)
    finally:
        t0 = time.monotonic()
        server.stop()
        elapsed = time.monotonic() - t0
    assert not server.is_alive()  # before the fix: still alive 140 s later
    assert elapsed < GRACEFUL_SHUTDOWN_SECONDS + 5  # before the fix: 20 s
    assert not desktop.port_in_use("127.0.0.1", cfg.ui.port)  # reopening the app works at once


def test_refusal_after_header_read_blames_ps5_not_firewall(tmp_path: Path) -> None:
    """2026-12-23: PS5 read the 64 KB header, then DPI answered HTTP 500 'install failed'."""
    catalog = _catalog(tmp_path)
    tracker = DownloadTracker()

    class HeaderThenRefuse(_Dpi):
        def submit_install(self, url: str, keep_waiting=None) -> SubmitResult:
            self.submitted.append(url)
            token = url.rsplit("/", 1)[-1]
            tracker.stream_started(token, 10 * 1024 * 1024)
            tracker.bytes_sent(token, 0, 65536)
            tracker.stream_ended(token)
            return SubmitResult(False, "DPI v2 từ chối (HTTP 500): install failed", '{"res":"-1","error":"install failed"}')

    dpi = HeaderThenRefuse()
    q = _queue(catalog, dpi, downloads=tracker)
    q.start()
    try:
        a = _add(catalog, tmp_path)
        q.enqueue(a)
        _wait(lambda: catalog.get(a).status is S.FAILED)
        err = catalog.get(a).error
        assert err.startswith("DPI v2 từ chối (HTTP 500)")
        assert "64 KB" in err and "PS5 đã nhận gói nhưng chưa tải" in err and "Firewall" not in err
        assert len(dpi.submitted) == 1  # never retried automatically
    finally:
        q.stop()


def test_human_bytes() -> None:
    assert queue_core._human_bytes(65536) == "64 KB"
    assert queue_core._human_bytes(5 * 1024**2) == "5.0 MB"
    assert queue_core._human_bytes(3 * 1024**3) == "3.00 GB"

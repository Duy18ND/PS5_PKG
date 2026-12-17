"""Big packages: DPI v2 answers only after the PS5 downloaded the whole file.

The queue must keep waiting (one command at a time) while the PS5 is visibly downloading the package,
fail with a clear message if the download stalls, and behave as before if the PS5 never fetches it.
"""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ps5hub.catalog import Catalog
from ps5hub.config import DpiV2Submit
from ps5hub.dpi import DpiUnavailable
from ps5hub.dpi.v2 import DpiV2Client
from ps5hub.install_queue import InstallQueue
from ps5hub.install_queue import core as queue_core
from ps5hub.models import PackageStatus, PkgInfo, PkgKind, SubmitResult
from ps5hub.server.downloads import DownloadTracker, _add_range
from ps5hub.server.pkg_server import create_pkg_app

S = PackageStatus
URL = "http://192.168.1.10:8800/pkg/tok/game.pkg"


# ---------------------------------------------------------------- tracker


def test_add_range_merges() -> None:
    ranges: list[list[int]] = []
    for s, e in [(100, 200), (0, 50), (50, 100), (300, 400), (150, 350), (500, 600)]:
        _add_range(ranges, s, e)
    assert ranges == [[0, 400], [500, 600]]


def test_tracker_counts_distinct_bytes_and_idle() -> None:
    now = [0.0]
    t = DownloadTracker(clock=lambda: now[0])
    assert t.progress("tok") is None
    t.stream_started("tok", 1000)
    t.bytes_sent("tok", 0, 64)
    t.bytes_sent("tok", 0, 64)  # header re-read: not counted twice
    t.bytes_sent("tok", 500, 800)
    p = t.progress("tok")
    assert (p.covered, p.active_streams, p.idle_seconds) == (364, 1, 0.0)
    now[0] = 30
    assert t.progress("tok").idle_seconds == 30  # an open but silent stream is idle too
    t.stream_ended("tok")
    t.reset("tok")
    assert t.progress("tok") is None


def test_pkg_server_reports_ps5_downloads(config, tmp_path: Path) -> None:
    f = tmp_path / "game.pkg"
    f.write_bytes(bytes(range(256)) * 40)
    token = "tok_" + "b" * 28
    tracker = DownloadTracker()
    client = TestClient(create_pkg_app(config, {token: f}.get, downloads=tracker), client=("192.168.1.50", 4000))
    assert client.get(f"/pkg/{token}", headers={"Range": "bytes=0-99"}).status_code == 206
    assert client.get(f"/pkg/{token}", headers={"Range": "bytes=5000-"}).status_code == 206
    assert client.head(f"/pkg/{token}").status_code == 200  # HEAD sends no bytes
    p = tracker.progress(token)
    assert (p.size, p.covered, p.active_streams) == (10240, 100 + 5240, 0)


# ---------------------------------------------------------------- DPI v2 client waits


class _SlowHandler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        time.sleep(self.server.delay)
        reply = b'{"res":"0"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


@pytest.fixture
def slow_v2():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
    srv.daemon_threads = True
    srv.delay = 2.5
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _client(srv, timeout: float = 0.5) -> DpiV2Client:
    return DpiV2Client("127.0.0.1", srv.server_address[1], timeout, DpiV2Submit("/api/install", "POST", '{"url": "{url}"}', "application/json"))


def test_v2_waits_while_ps5_downloads(slow_v2) -> None:
    asked = []
    result = _client(slow_v2).submit_install(URL, keep_waiting=lambda: asked.append(1) or True)
    assert result.accepted is True
    assert asked  # waited past dpi_timeout only because the PS5 was busy
    assert "sau" in result.message


def test_v2_gives_up_when_nothing_happens(slow_v2) -> None:
    t0 = time.monotonic()
    with pytest.raises(DpiUnavailable) as exc:
        _client(slow_v2).submit_install(URL, keep_waiting=lambda: False)
    assert exc.value.sent is True  # never retried automatically
    assert time.monotonic() - t0 < 2.0
    assert "không trả lời" in str(exc.value)


def test_v2_without_keep_waiting_times_out(slow_v2) -> None:
    with pytest.raises(DpiUnavailable) as exc:
        _client(slow_v2).submit_install(URL)
    assert exc.value.sent is True


# ---------------------------------------------------------------- queue


class _DownloadingDpi:
    """Fake DPI v2: like the real one, answers only after the PS5 finished downloading."""

    timeout = 1.0

    def __init__(self, tracker: DownloadTracker) -> None:
        self.tracker = tracker
        self.submitted: list[str] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.stall_at: float | None = None  # fraction where the PS5 stops downloading
        self.lock = threading.Lock()

    def ping(self) -> bool:
        return True

    def submit_install(self, url: str, keep_waiting=None) -> SubmitResult:
        with self.lock:
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            self.submitted.append(url)
            token = url.rsplit("/", 1)[-1]
            size = 1000
            self.tracker.stream_started(token, size)
            for i in range(10):
                if self.stall_at is not None and i / 10 >= self.stall_at:
                    break
                self.tracker.bytes_sent(token, i * 100, (i + 1) * 100)
                time.sleep(0.02)
                assert keep_waiting is not None and keep_waiting()  # mid-download: keep waiting
            self.tracker.stream_ended(token)
            if self.stall_at is not None:
                while keep_waiting():
                    time.sleep(0.02)
                raise DpiUnavailable("DPI v2 không trả lời sau 3 phút (lệnh có thể đã được nhận)", sent=True)
            return SubmitResult(True, "DPI v2 đã nhận lệnh cài", '{"res":"0"}')
        finally:
            with self.lock:
                self.in_flight -= 1


_n = [0]


def _add(catalog: Catalog, tmp_path: Path) -> int:
    _n[0] += 1
    p = tmp_path / f"big{_n[0]}.pkg"
    p.write_bytes(b"x")
    pkg = catalog.add_file(p)
    catalog.set_parsed(
        pkg.id,
        PkgInfo(
            content_id=f"UP0000-CUSA0000{_n[0]}_00-BIG{_n[0]:013d}",
            title_id=f"CUSA0000{_n[0]}",
            title="Big",
            app_ver="01.00",
            version="01.00",
            category="gd",
            pkg_kind=PkgKind.BASE,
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


@pytest.fixture
def setup(tmp_path: Path):
    catalog = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    catalog.init_schema()
    tracker = DownloadTracker()
    dpi = _DownloadingDpi(tracker)
    q = InstallQueue(catalog, dpi, url_for_token=lambda t: f"http://pc/pkg/{t}", min_gap_seconds=0, downloads=tracker)
    q.start()
    yield catalog, dpi, q
    q.stop()


def test_big_download_is_sent_not_failed(setup, tmp_path: Path) -> None:
    catalog, dpi, q = setup
    a, b = _add(catalog, tmp_path), _add(catalog, tmp_path)
    q.enqueue(a)
    q.enqueue(b)
    _wait(lambda: catalog.get(b).status is S.SENT)
    assert catalog.get(a).status is S.SENT
    assert dpi.max_in_flight == 1  # second command only after the first download finished
    assert q.snapshot().paused is False


def test_stalled_download_fails_with_progress(setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, dpi, q = setup
    monkeypatch.setattr(queue_core, "DOWNLOAD_STALL_SECONDS", 0.2)
    dpi.stall_at = 0.3
    a = _add(catalog, tmp_path)
    q.enqueue(a)
    _wait(lambda: catalog.get(a).status is S.FAILED)
    assert "PS5 đã tải 30%" in catalog.get(a).error
    assert q.snapshot().paused is True  # not burning through the rest of the queue
    assert "ngừng tải giữa chừng" in q.snapshot().pause_reason


def test_ps5_never_fetched_keeps_old_message(tmp_path: Path) -> None:
    catalog = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    catalog.init_schema()
    tracker = DownloadTracker()

    class NoDownload:
        timeout = 1.0

        def ping(self) -> bool:
            return True

        def submit_install(self, url, keep_waiting=None):
            assert keep_waiting is not None and keep_waiting() is False
            raise DpiUnavailable("DPI v2 không trả lời sau 10 giây (lệnh có thể đã được nhận)", sent=True)

    q = InstallQueue(catalog, NoDownload(), url_for_token=lambda t: f"http://pc/pkg/{t}", min_gap_seconds=0, downloads=tracker)
    q.start()
    try:
        a = _add(catalog, tmp_path)
        q.enqueue(a)
        _wait(lambda: catalog.get(a).status is S.FAILED)
        assert catalog.get(a).error.startswith("DPI v2 không trả lời sau 10 giây")
    finally:
        q.stop()


# ---------------------------------------------------------------- end to end


class _DownloadingDpiHandler(BaseHTTPRequestHandler):
    """Like Elf Arsenal DPI v2: on POST /api/install, download the whole pkg (slowly), THEN answer."""

    def log_message(self, *a) -> None:
        pass

    def do_POST(self) -> None:
        import http.client
        import json
        from urllib.parse import urlsplit

        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        parts = urlsplit(json.loads(body)["url"])
        size = self.server.size
        step = 64 * 1024
        for start in range(0, size, step):
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
            try:
                conn.request("GET", parts.path, headers={"Range": f"bytes={start}-{min(size, start + step) - 1}"})
                conn.getresponse().read()
            finally:
                conn.close()
            time.sleep(self.server.chunk_delay)
        reply = b'{"res":"0"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def test_end_to_end_big_package(tmp_path: Path, raw_config) -> None:
    import uvicorn

    from ps5hub.config import parse_config
    from ps5hub.main import _ManagedServer
    from ps5hub.services import download_url

    size = 30 * 64 * 1024  # 30 chunks × 0.1 s ≈ 3 s of "download" > dpi_timeout 1.5 s
    pkg_port = _free_port()
    raw_config["pkg_server"].update({"bind_host": "127.0.0.1", "port": pkg_port})
    cfg = parse_config(raw_config, base_dir=tmp_path)
    cfg.ensure_dirs()
    catalog = Catalog(cfg.paths.db_path, cfg.paths.icons_dir)
    catalog.init_schema()
    tracker = DownloadTracker()

    pid = _add(catalog, tmp_path)
    catalog.get(pid).path.write_bytes(b"\0" * size)
    app = create_pkg_app(cfg, lambda t: (p.path if (p := catalog.get_by_token(t)) else None), downloads=tracker)
    server = _ManagedServer(uvicorn.Config(app, host="127.0.0.1", port=pkg_port, log_config=None))
    threading.Thread(target=server.run, daemon=True).start()
    _wait(lambda: server.started)

    dpi_srv = ThreadingHTTPServer(("127.0.0.1", 0), _DownloadingDpiHandler)
    dpi_srv.daemon_threads = True
    dpi_srv.size, dpi_srv.chunk_delay = size, 0.1
    threading.Thread(target=dpi_srv.serve_forever, daemon=True).start()

    dpi = _client(dpi_srv, timeout=1.5)
    q = InstallQueue(
        catalog,
        dpi,
        url_for_token=lambda t: download_url(catalog, "127.0.0.1", pkg_port, t),
        min_gap_seconds=0,
        downloads=tracker,
    )
    q.start()
    try:
        q.enqueue(pid)
        _wait(lambda: catalog.get(pid).status is not S.QUEUED)
        _wait(lambda: catalog.get(pid).status in (S.SENT, S.FAILED), timeout=15)
        pkg = catalog.get(pid)
        assert pkg.status is S.SENT, pkg.error
        progress = tracker.progress(pkg.token)
        assert progress is not None and progress.covered == size
    finally:
        q.stop()
        dpi_srv.shutdown()
        dpi_srv.server_close()
        server.should_exit = True


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_reinstall_does_not_show_previous_progress(tmp_path: Path) -> None:
    """Regression (demo 2026-12-09): the UI showed "PS5 tải 100%" from the previous install."""
    catalog = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    catalog.init_schema()
    tracker = DownloadTracker()
    seen: list[object] = []

    class Dpi:
        timeout = 1.0

        def ping(self) -> bool:
            seen.append(("ping", tracker.progress(token)))
            return True

        def submit_install(self, url, keep_waiting=None):
            seen.append(("submit", tracker.progress(token)))
            return SubmitResult(True, "ok", '{"res":"0"}')

    pid = _add(catalog, tmp_path)
    token = catalog.get(pid).token
    tracker.stream_started(token, 1000)
    tracker.bytes_sent(token, 0, 1000)  # previous install: 100%
    tracker.stream_ended(token)
    q = InstallQueue(catalog, Dpi(), url_for_token=lambda t: f"http://pc/pkg/{t}", min_gap_seconds=0, downloads=tracker)
    q.start()
    try:
        q.enqueue(pid)
        _wait(lambda: catalog.get(pid).status is S.SENT)
    finally:
        q.stop()
    assert seen == [("ping", None), ("submit", None)]  # cleared before the PS5 is even pinged

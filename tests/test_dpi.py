from __future__ import annotations

import json
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ps5hub.config import ConfigError, DpiV2Submit, parse_config
from ps5hub.dpi import (
    DpiNotConfigured,
    DpiProtocolError,
    DpiUnavailable,
    DpiV1Client,
    DpiV2Client,
    create_dpi_client,
)
from ps5hub.dpi.v2 import render_request

URL = "http://192.168.1.10:8800/pkg/abc def"


# ---------------------------------------------------------------- fake DPI v1 (raw TCP)


class FakeV1:
    """One-shot-per-connection TCP server. `behave(conn, received_bytes)` decides the reply."""

    def __init__(self, behave: Callable[[socket.socket, bytes], None]) -> None:
        self.behave = behave
        self.received: list[bytes] = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                data = b""
                try:
                    while not data.endswith(b"}"):
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                except OSError:
                    pass
                self.received.append(data)
                if data:
                    try:
                        self.behave(conn, data)
                    except OSError:
                        pass

    def close(self) -> None:
        self.sock.close()


@pytest.fixture
def fake_v1():
    servers: list[FakeV1] = []

    def make(behave):
        s = FakeV1(behave)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.close()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_v1_accepted(fake_v1) -> None:
    srv = fake_v1(lambda c, d: c.sendall(b'{"res":"0"}'))
    result = DpiV1Client("127.0.0.1", srv.port, 2).submit_install(URL)
    assert result.accepted is True
    assert json.loads(srv.received[0]) == {"type": "direct", "url": URL}


def test_v1_accepted_numeric_and_trailing_newline(fake_v1) -> None:
    srv = fake_v1(lambda c, d: c.sendall(b'{"res": 0}\n'))
    assert DpiV1Client("127.0.0.1", srv.port, 2).submit_install(URL).accepted is True


def test_v1_reply_in_pieces(fake_v1) -> None:
    def behave(c, d):
        c.sendall(b'{"re')
        c.sendall(b's":"0"}')

    srv = fake_v1(behave)
    assert DpiV1Client("127.0.0.1", srv.port, 2).submit_install(URL).accepted is True


def test_v1_refused(fake_v1) -> None:
    srv = fake_v1(lambda c, d: c.sendall(b'{"res":"-2147483647"}'))
    result = DpiV1Client("127.0.0.1", srv.port, 2).submit_install(URL)
    assert result.accepted is False
    assert "res=-2147483647" in result.message


@pytest.mark.parametrize("reply", [b"not json", b'{"ok":1}', b"[1,2]"])
def test_v1_protocol_errors(fake_v1, reply: bytes) -> None:
    srv = fake_v1(lambda c, d: c.sendall(reply))
    with pytest.raises(DpiProtocolError):
        DpiV1Client("127.0.0.1", srv.port, 1).submit_install(URL)


def test_v1_closed_without_reply(fake_v1) -> None:
    srv = fake_v1(lambda c, d: None)
    with pytest.raises(DpiProtocolError, match="không trả lời"):
        DpiV1Client("127.0.0.1", srv.port, 2).submit_install(URL)


def test_v1_timeout_after_send_is_marked_sent(fake_v1) -> None:
    hold = threading.Event()
    srv = fake_v1(lambda c, d: hold.wait(3))
    with pytest.raises(DpiUnavailable) as exc:
        DpiV1Client("127.0.0.1", srv.port, 0.3).submit_install(URL)
    hold.set()
    assert exc.value.sent is True  # must not be retried automatically


def test_v1_refused_connection_is_not_sent() -> None:
    with pytest.raises(DpiUnavailable) as exc:
        DpiV1Client("127.0.0.1", free_port(), 1).submit_install(URL)
    assert exc.value.sent is False


def test_v1_ping(fake_v1) -> None:
    srv = fake_v1(lambda c, d: None)
    assert DpiV1Client("127.0.0.1", srv.port, 1).ping() is True
    assert DpiV1Client("127.0.0.1", free_port(), 1).ping() is False
    assert srv.received == [] or srv.received == [b""]  # ping never sends a command


# ---------------------------------------------------------------- fake DPI v2 (HTTP)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.requests.append((self.command, self.path, self.headers.get("Content-Type"), body))
        status, reply = self.server.reply
        self.send_response(status)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    do_GET = do_POST = _handle


@pytest.fixture
def fake_v2():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.requests = []
    srv.reply = (200, b'{"status":"ok"}')
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def submit(path="/install", method="POST", body='{"url": "{url}"}', ct="application/json") -> DpiV2Submit:
    return DpiV2Submit(path=path, method=method, body=body, content_type=ct)


def test_v2_not_configured() -> None:
    client = DpiV2Client("127.0.0.1", free_port(), 1, submit(path=""))
    with pytest.raises(DpiNotConfigured, match="T0"):
        client.submit_install(URL)


def test_v2_json_post(fake_v2) -> None:
    port = fake_v2.server_address[1]
    result = DpiV2Client("127.0.0.1", port, 2, submit()).submit_install(URL)
    assert result.accepted is True and "200" in result.message
    method, path, ct, body = fake_v2.requests[0]
    assert (method, path, ct) == ("POST", "/install", "application/json")
    assert json.loads(body) == {"url": URL}


def test_v2_json_escaping_of_hostile_url(fake_v2) -> None:
    port = fake_v2.server_address[1]
    nasty = 'http://x/pkg/a"b\\c'
    DpiV2Client("127.0.0.1", port, 2, submit()).submit_install(nasty)
    assert json.loads(fake_v2.requests[0][3]) == {"url": nasty}


def test_v2_get_with_url_in_query(fake_v2) -> None:
    port = fake_v2.server_address[1]
    DpiV2Client("127.0.0.1", port, 2, submit(path="/install?url={url}", method="GET", body="")).submit_install(URL)
    method, path, _, body = fake_v2.requests[0]
    assert method == "GET" and body == b""
    assert path == "/install?url=http%3A%2F%2F192.168.1.10%3A8800%2Fpkg%2Fabc%20def"


def test_v2_form_post(fake_v2) -> None:
    port = fake_v2.server_address[1]
    sub = submit(body="url={url}&type=direct", ct="application/x-www-form-urlencoded")
    DpiV2Client("127.0.0.1", port, 2, sub).submit_install(URL)
    assert fake_v2.requests[0][3] == b"url=http%3A%2F%2F192.168.1.10%3A8800%2Fpkg%2Fabc%20def&type=direct"


def test_v2_refused(fake_v2) -> None:
    fake_v2.reply = (500, b"install failed")
    result = DpiV2Client("127.0.0.1", fake_v2.server_address[1], 2, submit()).submit_install(URL)
    assert result.accepted is False
    assert "500" in result.message and "install failed" in result.message


def test_v2_unreachable_not_sent() -> None:
    with pytest.raises(DpiUnavailable) as exc:
        DpiV2Client("127.0.0.1", free_port(), 1, submit()).submit_install(URL)
    assert exc.value.sent is False


def test_v2_ping(fake_v2) -> None:
    assert DpiV2Client("127.0.0.1", fake_v2.server_address[1], 1, submit()).ping() is True
    assert fake_v2.requests == []  # ping is a bare TCP connect, no HTTP request
    assert DpiV2Client("127.0.0.1", free_port(), 1, submit()).ping() is False


def test_render_request_text_body() -> None:
    path, body = render_request(submit(body="{url}", ct="text/plain"), URL)
    assert body == URL.encode()


# ---------------------------------------------------------------- config + factory


def test_factory(tmp_path: Path, raw_config) -> None:
    raw_config["ps5"]["dpi_mode"] = "v1"
    c1 = create_dpi_client(parse_config(raw_config, base_dir=tmp_path))
    assert isinstance(c1, DpiV1Client) and (c1.host, c1.port) == ("192.168.1.50", 9090)
    raw_config["ps5"]["dpi_mode"] = "v2"
    raw_config["ps5"]["dpi_v2_submit_path"] = "/install"
    c2 = create_dpi_client(parse_config(raw_config, base_dir=tmp_path))
    assert isinstance(c2, DpiV2Client) and c2.port == 12800 and c2.submit.configured


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"dpi_v2_submit_path": "install"}, "bắt đầu bằng '/'"),
        ({"dpi_v2_submit_path": "http://evil/x"}, "bắt đầu bằng '/'"),
        ({"dpi_v2_submit_path": "/install", "dpi_v2_submit_body": "{}"}, "{url}"),
        ({"dpi_v2_submit_path": "/install", "dpi_v2_submit_method": "GET"}, "{url}"),
        ({"dpi_v2_submit_method": "PUT"}, "GET hoặc POST"),
        ({"dpi_v2_submit_path": 5}, "chuỗi"),
    ],
)
def test_v2_submit_config_validation(tmp_path: Path, raw_config, overrides, match) -> None:
    raw_config["ps5"].update(overrides)
    with pytest.raises(ConfigError, match=match):
        parse_config(raw_config, base_dir=tmp_path)


@pytest.mark.parametrize(("reply", "accepted"), [(b'{"res":"0"}', True), (b'{"res":0}', True), (b'{"res":"1","msg":"x"}', False), (b'{"res":"-2"}', False), (b'{"status":"ok"}', True), (b"OK", True)])
def test_v2_res_field_in_200_reply(fake_v2, reply: bytes, accepted: bool) -> None:
    """Real "Elf Arsenal DPI v2": HTTP 200 + {"res": "0"} = queued, any other res = refused."""
    fake_v2.reply = (200, reply)
    result = DpiV2Client("127.0.0.1", fake_v2.server_address[1], 2, submit(path="/api/install")).submit_install(URL)
    assert result.accepted is accepted

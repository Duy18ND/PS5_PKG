from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ps5hub.config import Config
from ps5hub.server.pkg_server import (
    CHUNK_SIZE,
    ByteRange,
    RangeNotSatisfiable,
    build_download_url,
    create_pkg_app,
    parse_range,
)

PS5 = ("192.168.1.50", 40000)
TOKEN = "tok_" + "a" * 28
DATA = bytes(range(256)) * 40  # 10240 bytes


@pytest.fixture
def pkg_file(tmp_path: Path) -> Path:
    p = tmp_path / "game.pkg"
    p.write_bytes(DATA)
    return p


@pytest.fixture
def tokens(pkg_file: Path) -> dict[str, Path]:
    return {TOKEN: pkg_file}


def make_client(config: Config, tokens: dict[str, Path], client=PS5) -> TestClient:
    return TestClient(create_pkg_app(config, resolve_token=tokens.get), client=client)


# ---------------------------------------------------------------- parse_range


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("", None),
        ("bytes=0-99", ByteRange(0, 99)),
        ("bytes=100-", ByteRange(100, 999)),
        ("bytes=-100", ByteRange(900, 999)),
        ("bytes=-5000", ByteRange(0, 999)),  # suffix larger than file → whole file
        ("bytes=900-5000", ByteRange(900, 999)),  # end clamped
        ("bytes=999-999", ByteRange(999, 999)),
        (" Bytes = 0-0 ", ByteRange(0, 0)),
        ("bytes=0-1,5-6", None),  # multi-range → ignored, full file
        ("items=0-10", None),  # other unit → ignored
        ("bytes=abc", None),
        ("bytes=5-2", None),  # end < start → invalid → ignored
        ("bytes=-", None),
        ("bytes=1-x", None),
    ],
)
def test_parse_range(header: str | None, expected: ByteRange | None) -> None:
    assert parse_range(header, 1000) == expected


@pytest.mark.parametrize(("header", "size"), [("bytes=1000-", 1000), ("bytes=5000-6000", 1000), ("bytes=-0", 1000), ("bytes=0-", 0), ("bytes=-5", 0)])
def test_parse_range_unsatisfiable(header: str, size: int) -> None:
    with pytest.raises(RangeNotSatisfiable):
        parse_range(header, size)


# ---------------------------------------------------------------- full / range downloads


def test_full_download(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}")
    assert resp.status_code == 200
    assert resp.content == DATA
    assert resp.headers["content-length"] == str(len(DATA))
    assert resp.headers["accept-ranges"] == "bytes"
    assert resp.headers["content-type"] == "application/octet-stream"
    assert "content-range" not in resp.headers


def test_range_first_100(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-99"})
    assert resp.status_code == 206
    assert resp.content == DATA[:100]
    assert resp.headers["content-range"] == f"bytes 0-99/{len(DATA)}"
    assert resp.headers["content-length"] == "100"


def test_range_open_ended(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}", headers={"Range": "bytes=10000-"})
    assert resp.status_code == 206
    assert resp.content == DATA[10000:]
    assert resp.headers["content-range"] == f"bytes 10000-{len(DATA) - 1}/{len(DATA)}"


def test_range_suffix(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}", headers={"Range": "bytes=-7"})
    assert resp.status_code == 206
    assert resp.content == DATA[-7:]


def test_resume_pieces_reassemble(config: Config, tokens: dict[str, Path]) -> None:
    client = make_client(config, tokens)
    parts = [client.get(f"/pkg/{TOKEN}", headers={"Range": f"bytes={a}-{a + 3999}"}).content for a in range(0, len(DATA), 4000)]
    assert b"".join(parts) == DATA


def test_range_416(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}", headers={"Range": f"bytes={len(DATA)}-"})
    assert resp.status_code == 416
    assert resp.headers["content-range"] == f"bytes */{len(DATA)}"


def test_multi_range_sends_full(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-1,5-6"})
    assert resp.status_code == 200
    assert resp.content == DATA


def test_large_file_streamed_in_chunks(config: Config, tmp_path: Path) -> None:
    p = tmp_path / "big.pkg"
    big = os.urandom(CHUNK_SIZE * 2 + 123)
    p.write_bytes(big)
    resp = make_client(config, {TOKEN: p}).get(f"/pkg/{TOKEN}", headers={"Range": f"bytes={CHUNK_SIZE - 10}-"})
    assert resp.status_code == 206
    assert resp.content == big[CHUNK_SIZE - 10 :]


def test_empty_file(config: Config, tmp_path: Path) -> None:
    p = tmp_path / "empty.pkg"
    p.write_bytes(b"")
    client = make_client(config, {TOKEN: p})
    resp = client.get(f"/pkg/{TOKEN}")
    assert resp.status_code == 200 and resp.content == b""
    assert client.get(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-"}).status_code == 416


# ---------------------------------------------------------------- HEAD / If-Range / name suffix


def test_head(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).head(f"/pkg/{TOKEN}")
    assert resp.status_code == 200
    assert resp.content == b""
    assert resp.headers["content-length"] == str(len(DATA))
    assert resp.headers["accept-ranges"] == "bytes"
    assert resp.headers["etag"]


def test_head_with_range(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).head(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-9"})
    assert resp.status_code == 206
    assert resp.headers["content-length"] == "10"
    assert resp.headers["content-range"] == f"bytes 0-9/{len(DATA)}"


def test_if_range_match_and_mismatch(config: Config, tokens: dict[str, Path]) -> None:
    client = make_client(config, tokens)
    etag = client.head(f"/pkg/{TOKEN}").headers["etag"]
    ok = client.get(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-9", "If-Range": etag})
    assert ok.status_code == 206
    stale = client.get(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-9", "If-Range": '"old"'})
    assert stale.status_code == 200
    assert stale.content == DATA


def test_cosmetic_filename_suffix(config: Config, tokens: dict[str, Path]) -> None:
    resp = make_client(config, tokens).get(f"/pkg/{TOKEN}/Some%20Game.pkg", headers={"Range": "bytes=0-3"})
    assert resp.status_code == 206
    assert resp.content == DATA[:4]


# ---------------------------------------------------------------- security


@pytest.mark.parametrize("client", [("192.168.1.99", 1), ("10.0.0.5", 1), ("8.8.8.8", 1), ("testclient", 1)])
def test_ip_not_allowed(config: Config, tokens: dict[str, Path], client, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="ps5hub.pkg_server"):
        resp = make_client(config, tokens, client=client).get(f"/pkg/{TOKEN}")
    assert resp.status_code == 403
    assert DATA[:16] not in resp.content
    assert client[0] in caplog.text


@pytest.mark.parametrize("client", [("127.0.0.1", 1), ("::1", 1), ("::ffff:192.168.1.50", 1)])
def test_ip_allowed(config: Config, tokens: dict[str, Path], client) -> None:
    assert make_client(config, tokens, client=client).get(f"/pkg/{TOKEN}").status_code == 200


def test_extra_allowed_ip(tmp_path: Path, raw_config, tokens: dict[str, Path]) -> None:
    from ps5hub.config import parse_config

    raw_config["pkg_server"]["allowed_ips"] = ["192.168.1.77"]
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert make_client(cfg, tokens, client=("192.168.1.77", 1)).get(f"/pkg/{TOKEN}").status_code == 200


def test_403_even_for_unknown_paths(config: Config, tokens: dict[str, Path]) -> None:
    assert make_client(config, tokens, client=("192.168.1.99", 1)).get("/anything").status_code == 403


def test_unknown_token(config: Config, tokens: dict[str, Path]) -> None:
    assert make_client(config, tokens).get("/pkg/" + "b" * 32).status_code == 404


@pytest.mark.parametrize("bad", ["short", "..", "a" * 200, "a" * 20 + "%2E%2E", "a" * 20 + ".pkg"])
def test_malformed_token_never_reaches_resolver(config: Config, bad: str) -> None:
    seen: list[str] = []

    def resolver(token: str) -> Path | None:
        seen.append(token)
        return None

    client = TestClient(create_pkg_app(config, resolve_token=resolver), client=PS5)
    assert client.get(f"/pkg/{bad}").status_code == 404
    assert seen == []


@pytest.mark.parametrize("path", ["/pkg/../config.toml", "/pkg/%2e%2e/%2e%2e/config.toml", "/pkg/..%2Fconfig.toml", "/config.toml"])
def test_path_traversal(config: Config, tokens: dict[str, Path], path: str) -> None:
    resp = make_client(config, tokens).get(path)
    assert resp.status_code == 404


def test_resolver_returning_non_pkg_is_refused(config: Config, tmp_path: Path) -> None:
    secret = tmp_path / "config.toml"
    secret.write_text("secret")
    resp = make_client(config, {TOKEN: secret}).get(f"/pkg/{TOKEN}")
    assert resp.status_code == 404
    assert b"secret" not in resp.content


def test_file_deleted_after_registration(config: Config, tokens: dict[str, Path], pkg_file: Path) -> None:
    pkg_file.unlink()
    assert make_client(config, tokens).get(f"/pkg/{TOKEN}").status_code == 404


def test_directory_named_pkg_refused(config: Config, tmp_path: Path) -> None:
    d = tmp_path / "dir.pkg"
    d.mkdir()
    assert make_client(config, {TOKEN: d}).get(f"/pkg/{TOKEN}").status_code == 404


def test_only_get_and_head(config: Config, tokens: dict[str, Path]) -> None:
    client = make_client(config, tokens)
    assert client.post(f"/pkg/{TOKEN}").status_code == 405
    assert client.delete(f"/pkg/{TOKEN}").status_code == 405


def test_download_is_logged(config: Config, tokens: dict[str, Path], caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ps5hub.pkg_server"):
        make_client(config, tokens).get(f"/pkg/{TOKEN}", headers={"Range": "bytes=0-99"})
    assert "192.168.1.50" in caplog.text
    assert "bytes=0-99" in caplog.text
    assert "đã gửi 100/100 byte" in caplog.text


def test_client_disconnect_closes_file(pkg_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Mid-download disconnect must close the file at once (Windows: open handle blocks delete/move)."""
    import asyncio

    from ps5hub.server.pkg_server import _FileStreamResponse, _iter_file

    gen = _iter_file(pkg_file, 0, len(DATA), "192.168.1.50", "game.pkg")
    response = _FileStreamResponse(gen, media_type="application/octet-stream")
    sent_chunks = 0

    async def send(message) -> None:
        nonlocal sent_chunks
        if message["type"] == "http.response.body":
            sent_chunks += 1
            raise OSError("connection reset")

    async def receive():
        await asyncio.sleep(10)

    scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
    with caplog.at_level(logging.INFO, logger="ps5hub.pkg_server"), pytest.raises(Exception):
        asyncio.run(response(scope, receive, send))
    assert sent_chunks == 1
    assert gen.gi_frame is None  # generator closed
    pkg_file.unlink()  # would fail on Windows if the handle were still open
    assert "ngắt giữa chừng" in caplog.text


# ---------------------------------------------------------------- URL


def test_build_download_url() -> None:
    assert build_download_url("192.168.1.10", 8800, "abc") == "http://192.168.1.10:8800/pkg/abc"
    assert build_download_url("192.168.1.10", 8800, "abc", "Game: Ed/1.pkg") == "http://192.168.1.10:8800/pkg/abc/Game%3A%20Ed%2F1.pkg"

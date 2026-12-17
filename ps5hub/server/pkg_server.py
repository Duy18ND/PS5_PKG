"""Pkg download server — the ONLY thing exposed on the LAN.

Runs as a separate uvicorn server bound to the PC's LAN IP (see main.py). It exposes nothing but
`GET/HEAD /pkg/{token}` (and the same with a cosmetic trailing file name): no management API, no UI.

- Every request from an IP not allowed by `config.pkg_server.is_allowed` → 403 (logged).
- Token → file only through `TokenResolver` (catalog); a path never comes from the request.
- Single-range `Range` support (206 / 416 / 200), `If-Range`, streamed in 4 MB chunks.
- Every download is logged: client IP, range, bytes actually sent, finished or aborted.
"""

from __future__ import annotations

import functools
import ipaddress
import logging
import os
import re
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from email.utils import formatdate
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ps5hub.config import Config
from ps5hub.server.downloads import DownloadTracker

log = logging.getLogger("ps5hub.pkg_server")

CHUNK_SIZE = 4 * 1024 * 1024
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class TokenResolver(Protocol):
    def __call__(self, token: str) -> Path | None:
        """Return the .pkg path for a download token, or None if unknown. Implemented by catalog (T5)."""
        ...


class RangeNotSatisfiable(Exception):
    pass


@dataclass(frozen=True)
class ByteRange:
    start: int
    end: int  # inclusive

    @property
    def length(self) -> int:
        return self.end - self.start + 1


def parse_range(header: str | None, size: int) -> ByteRange | None:
    """Parse a `Range` header against a resource of `size` bytes.

    Returns None when the whole file should be sent (no header, malformed header, multiple ranges,
    or a non-bytes unit — RFC 9110 lets a server ignore those). Raises RangeNotSatisfiable when the
    single byte range is syntactically valid but outside the file.
    """
    if not header:
        return None
    unit, sep, spec = header.strip().partition("=")
    if not sep or unit.strip().lower() != "bytes":
        return None
    spec = spec.strip()
    if "," in spec:
        return None  # multipart/byteranges not supported; the PS5 asks for one range at a time
    first, dash, last = spec.partition("-")
    first, last = first.strip(), last.strip()
    if not dash or (first and not first.isdigit()) or (last and not last.isdigit()) or (not first and not last):
        return None
    if not first:  # suffix: last N bytes
        n = int(last)
        if n == 0 or size == 0:
            raise RangeNotSatisfiable
        return ByteRange(max(0, size - n), size - 1)
    start = int(first)
    end = int(last) if last else size - 1
    if last and end < start:
        return None  # invalid → ignore
    if start >= size:
        raise RangeNotSatisfiable
    return ByteRange(start, min(end, size - 1))


def _normalize_ip(host: str | None) -> str | None:
    if not host:
        return None
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return str(addr.ipv4_mapped)
    return str(addr)


def _etag(stat_size: int, mtime_ns: int) -> str:
    return f'"{stat_size:x}-{mtime_ns:x}"'


def _iter_file(
    path: Path,
    start: int,
    length: int,
    client_ip: str,
    label: str,
    on_start: Callable[[], None] | None = None,
    on_sent: Callable[[int, int], None] | None = None,
    on_end: Callable[[], None] | None = None,
) -> Iterator[bytes]:
    """Stream `length` bytes from `start`. Runs in Starlette's threadpool (sync generator).

    Hooks (download tracking): on_start() when streaming really begins, on_sent(start, end) after each
    chunk was handed to the client, on_end() once when the stream stops (finished or aborted).
    """
    sent = 0
    completed = False
    if on_start is not None:
        on_start()
    try:
        with path.open("rb", buffering=0) as f:
            f.seek(start)
            while sent < length:
                chunk = f.read(min(CHUNK_SIZE, length - sent))
                if not chunk:
                    log.warning("%s: file ngắn hơn dự kiến (bị sửa trong lúc tải?) %s", client_ip, label)
                    break
                yield chunk
                if on_sent is not None:
                    on_sent(start + sent, start + sent + len(chunk))
                sent += len(chunk)
        completed = sent == length
    finally:
        if on_end is not None:
            on_end()
        log.info(
            "%s %s: đã gửi %s/%s byte%s",
            client_ip,
            label,
            f"{sent:,}",
            f"{length:,}",
            "" if completed else " (ngắt giữa chừng)",
        )


def _lookup_file(resolve_token: TokenResolver, token: str, client_ip: str) -> tuple[Path, os.stat_result] | None:
    """Token → (path, stat) of a regular .pkg file, or None. Blocking: call from a worker thread."""
    path = resolve_token(token)
    if path is None:
        log.info("%s: token không tồn tại", client_ip)
        return None
    path = Path(path)
    if path.suffix.lower() != ".pkg":
        log.error("Resolver trả về file không phải .pkg: %s", path)
        return None
    try:
        st = path.stat()
    except OSError:
        log.warning("%s: file của token không còn trên đĩa: %s", client_ip, path)
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return path, st


class _FileStreamResponse(StreamingResponse):
    """StreamingResponse that always closes its file generator.

    Starlette does not close a sync generator when the client disconnects mid-download, so the file
    handle and the "bytes sent" log line would wait for garbage collection. Closing it explicitly
    releases the file immediately (important on Windows: an open handle blocks moving/deleting it).
    """

    def __init__(self, generator: Iterator[bytes], **kwargs) -> None:
        super().__init__(generator, **kwargs)
        self._generator = generator

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self._close_generator()

    async def _close_generator(self) -> None:
        # If the client vanished while a worker thread is inside f.read(), close() raises
        # "generator already executing": wait for that one chunk read (≤ 4 MB) to finish, then close.
        for _ in range(250):  # ~5 s max
            try:
                self._generator.close()
                return
            except ValueError:
                await anyio.sleep(0.02)
        log.warning("Không đóng được luồng đọc file sau 5 s (đĩa chậm?) — để GC đóng")


class _IpWhitelist:
    """Pure ASGI middleware (no BaseHTTPMiddleware: it buffers/complicates streaming responses)."""

    def __init__(self, app: ASGIApp, config: Config) -> None:
        self.app = app
        self.config = config

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":  # the pkg server has no websocket route: never accept one
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":  # lifespan
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        client_ip = _normalize_ip(client[0] if client else None)
        if client_ip is None or not self.config.pkg_server.is_allowed(client_ip):
            log.warning("Từ chối %s %s từ IP không được phép: %s", scope.get("method"), scope.get("path"), client_ip)
            await JSONResponse({"detail": "Forbidden"}, status_code=403)(scope, receive, send)
            return
        scope.setdefault("state", {})["client_ip"] = client_ip
        await self.app(scope, receive, send)


def create_pkg_app(config: Config, resolve_token: TokenResolver, downloads: DownloadTracker | None = None) -> FastAPI:
    """`downloads`: records what the PS5 fetches, so the install queue can follow a long DPI v2 install."""
    app = FastAPI(title="PS5 PKG Hub — pkg server", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.resolve_token = resolve_token
    app.add_middleware(_IpWhitelist, config=config)

    async def serve_pkg(request: Request, token: str) -> Response:
        client_ip: str = request.state.client_ip
        not_found = JSONResponse({"detail": "Not found"}, status_code=404)
        if not TOKEN_RE.fullmatch(token):
            return not_found
        # SQLite lookup + stat() block: run them off the event loop shared with the UI server.
        found = await anyio.to_thread.run_sync(_lookup_file, resolve_token, token, client_ip)
        if found is None:
            return not_found
        path, st = found

        size = st.st_size
        etag = _etag(size, st.st_mtime_ns)
        base_headers = {
            "Accept-Ranges": "bytes",
            "ETag": etag,
            "Last-Modified": formatdate(st.st_mtime, usegmt=True),
            "Cache-Control": "no-store",
        }

        range_header = request.headers.get("range")
        if_range = request.headers.get("if-range")
        if range_header and if_range and if_range.strip() not in (etag, base_headers["Last-Modified"]):
            range_header = None  # file changed since the client's partial copy → send everything

        try:
            byte_range = parse_range(range_header, size)
        except RangeNotSatisfiable:
            log.info("%s %s: range không hợp lệ %r (size %d)", client_ip, path.name, range_header, size)
            return Response(status_code=416, headers={**base_headers, "Content-Range": f"bytes */{size}"})

        if byte_range is None:
            status, start, length = 200, 0, size
            headers = dict(base_headers)
        else:
            status, start, length = 206, byte_range.start, byte_range.length
            headers = {**base_headers, "Content-Range": f"bytes {byte_range.start}-{byte_range.end}/{size}"}
        headers["Content-Length"] = str(length)
        label = f"{path.name} [{start}-{start + length - 1}/{size}]" if length else f"{path.name} [rỗng]"

        if request.method == "HEAD":
            log.info("%s HEAD %s", client_ip, label)
            return Response(status_code=status, headers=headers, media_type="application/octet-stream")

        log.info("%s GET %s range=%r", client_ip, label, range_header)
        on_start = on_sent = on_end = None
        if downloads is not None and length:
            on_start = functools.partial(downloads.stream_started, token, size)
            on_sent = functools.partial(downloads.bytes_sent, token)
            on_end = functools.partial(downloads.stream_ended, token)
        return _FileStreamResponse(
            _iter_file(path, start, length, client_ip, label, on_start, on_sent, on_end),
            status_code=status,
            headers=headers,
            media_type="application/octet-stream",
        )

    app.add_api_route("/pkg/{token}", serve_pkg, methods=["GET", "HEAD"], include_in_schema=False)
    # Same file, cosmetic name at the end — some installers may want a URL ending in ".pkg" (CẦN XÁC MINH).
    app.add_api_route("/pkg/{token}/{filename}", serve_pkg, methods=["GET", "HEAD"], include_in_schema=False)
    return app


_URL_NAME_BAD = re.compile(r"[^A-Za-z0-9._-]+")


def download_name(file_name: str) -> str:
    """ASCII, URL-safe "<name>.pkg" for the cosmetic last URL segment (DPI v2 expects …/x.pkg)."""
    stem = file_name[:-4] if file_name.lower().endswith(".pkg") else file_name
    stem = _URL_NAME_BAD.sub("_", stem).strip("._")[:80] or "game"
    return stem + ".pkg"


def build_download_url(host: str, port: int, token: str, filename: str | None = None) -> str:
    """URL the PS5 will download from, e.g. http://192.168.1.10:8800/pkg/<token>[/<name>.pkg].

    `filename` is cosmetic (ignored by the server) and URL-encoded.
    """
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"  # IPv6 literal
    url = f"http://{host}:{port}/pkg/{token}"  # NOSONAR - LAN-only; PS5 DPI only supports plain HTTP
    if filename:
        url += "/" + quote(filename, safe="")
    return url

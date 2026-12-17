"""Entry point: two separate servers in one process.

1. UI/API server  — bound to 127.0.0.1 only. Web UI + management API. Never reachable from the LAN.
2. Pkg server     — bound to the PC's LAN IP. Only `/pkg/{token}` for the whitelisted PS5.

Splitting them means a mistake in the API (T5) can never expose control of the tool to the LAN.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import logging
import signal
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from ps5hub import __version__
from ps5hub.api import icons_router
from ps5hub.api import router as api_router
from ps5hub.api.routes import ApiError, api_error_handler
from ps5hub.config import Config, ConfigError, load_config
from ps5hub.server.pkg_server import create_pkg_app
from ps5hub.services import Services, build_services

log = logging.getLogger("ps5hub")

STATIC_DIR = Path(__file__).parent / "web" / "static"
# On shutdown, open downloads (the PS5 streaming a 50 GB file) are cut after this many seconds. Without it
# uvicorn waits for them to finish: closing the app window left the process (and ports 8000/8800) alive
# until the PS5 finished, so reopening the app said "Cổng 8000 đang bận".
GRACEFUL_SHUTDOWN_SECONDS = 3
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


class _LocalOnlyGuard:
    """Pure ASGI middleware (streams large uploads untouched).

    Host check blocks DNS-rebinding; Origin check blocks other websites open in the same browser
    from POSTing to this local API (CSRF). Both matter because the API controls the PS5.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):  # lifespan
            await self.app(scope, receive, send)
            return
        reason = _reject_reason(scope)
        if reason is not None:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"detail": reason}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _reject_reason(scope: Scope) -> str | None:
    headers = Headers(scope=scope)
    host_parts = urlsplit(f"//{headers.get('host', '')}")
    if not _is_loopback_host(host_parts.hostname):
        return "Host không hợp lệ"
    host_port = _port(host_parts, "http")
    if host_port is None:
        return "Host không hợp lệ"
    if scope["type"] == "http" and scope["method"] in SAFE_METHODS:
        return None
    # State-changing request (or websocket handshake): it must come from this UI itself.
    # Sec-Fetch-Site is set by the browser and cannot be forged by a page; "same-site" is refused too
    # (another local port is a different app). Origin/Referer, when present, must be loopback AND the
    # same port as Host — for browsers that do not send Sec-Fetch-Site.
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site not in ("same-origin", "none"):
        return "Yêu cầu từ trang khác bị chặn"
    for name in ("origin", "referer"):
        value = headers.get(name)
        if value is None:
            continue
        parts = urlsplit(value)
        if not _is_loopback_host(parts.hostname) or _port(parts, parts.scheme) != host_port:
            return "Origin không hợp lệ"
    return None


def _port(parts, scheme: str) -> int | None:
    """Explicit port, else the scheme default; None if malformed."""
    try:
        port = parts.port
    except ValueError:
        return None
    return port if port is not None else {"http": 80, "https": 443, "ws": 80, "wss": 443}.get(scheme)


def create_ui_app(config: Config, services: Services | None = None) -> FastAPI:
    """Management UI + API. Without `services` only /health and the static UI are served (tests)."""

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        if services is not None:
            services.start()
        try:
            yield
        finally:
            if services is not None:
                services.stop()

    app = FastAPI(title="PS5 PKG Hub", version=__version__, lifespan=lifespan)
    app.state.config = config
    app.state.services = services
    app.add_middleware(_LocalOnlyGuard)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "dpi_mode": config.ps5.dpi_mode}

    if services is not None:
        app.add_exception_handler(ApiError, api_error_handler)
        app.include_router(api_router)
        app.include_router(icons_router)

    # Must stay last: it catches every path not matched above.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="web")
    return app


class _ManagedServer(uvicorn.Server):
    """Uvicorn server that leaves signal handling to `serve()`.

    Stock uvicorn installs its own handler per server (the second one overwrites the first) and
    re-raises the signal when it stops, which kills the process while the other server is still
    shutting down. We install one handler that stops both servers cleanly.
    """

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


@contextlib.contextmanager
def _stop_on_signals(servers: list[uvicorn.Server]) -> Iterator[None]:
    def handle(sig: int, frame: object) -> None:
        for s in servers:
            if s.should_exit:  # second Ctrl+C → don't wait for open connections
                s.force_exit = True
            s.should_exit = True

    sigs = [signal.SIGINT, signal.SIGTERM] + ([signal.SIGBREAK] if hasattr(signal, "SIGBREAK") else [])
    previous = {sig: signal.signal(sig, handle) for sig in sigs}
    try:
        yield
    finally:
        for sig, old in previous.items():
            signal.signal(sig, old)


def build_servers(config: Config, pkg_host: str, *, log_config: object = uvicorn.config.LOGGING_CONFIG):
    """(ui_server, pkg_server), not started. Their `should_exit` stops them from any thread.

    log_config=None: uvicorn logs through the root logger only (the windowed .exe has no console).
    """
    services = build_services(config, pkg_host)
    ui_app = create_ui_app(config, services)
    pkg_app = create_pkg_app(config, resolve_token=services.resolve_token, downloads=services.downloads)

    common = {"log_level": "info", "log_config": log_config, "timeout_graceful_shutdown": GRACEFUL_SHUTDOWN_SECONDS}
    ui_server = _ManagedServer(uvicorn.Config(ui_app, host=config.ui.host, port=config.ui.port, **common))
    pkg_server = _ManagedServer(
        uvicorn.Config(
            pkg_app,
            host=pkg_host,
            port=config.pkg_server.port,
            timeout_keep_alive=30,
            access_log=False,  # pkg_server.py already logs every GET/HEAD/403/416 with range and bytes sent
            **common,
        )
    )
    return ui_server, pkg_server


async def run_servers(config: Config, pkg_host: str, servers: tuple[uvicorn.Server, uvicorn.Server]) -> None:
    ui_server, pkg_server = servers
    log.info("Giao diện: http://%s:%d  (chỉ máy này truy cập được)", config.ui.host, config.ui.port)
    log.info(
        "Pkg server: http://%s:%d  (chỉ cho phép: %s + 127.0.0.1)",
        pkg_host,
        config.pkg_server.port,
        ", ".join(config.pkg_server.allowed_ips),
    )

    await asyncio.gather(ui_server.serve(), pkg_server.serve())


async def serve(config: Config, pkg_host: str) -> None:
    servers = build_servers(config, pkg_host)
    with _stop_on_signals(list(servers)):
        await run_servers(config, pkg_host, servers)


def main(argv: list[str] | None = None) -> None:
    # Windows consoles/redirects default to cp1252/cp437, which garbles Vietnamese messages
    # (even --help: reconfigure before argparse prints anything).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(prog="ps5hub", description="PS5 PKG Hub")
    parser.add_argument("--config", type=Path, default=None, help="đường dẫn config.toml")
    parser.add_argument("--check-config", action="store_true", help="chỉ kiểm tra config rồi thoát (run.bat dùng)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Lỗi cấu hình: {exc}", file=sys.stderr)
        sys.exit(2)
    try:
        pkg_host = config.pkg_server_host()
    except (ValueError, OSError) as exc:  # no LAN route to the PS5
        print(f"Lỗi mạng: không tìm được IP LAN của PC để PS5 tải file ({exc}).", file=sys.stderr)
        sys.exit(2)
    if args.check_config:  # run.bat: stop before opening the browser if the app could not start
        print(f"Config hợp lệ — giao diện: http://127.0.0.1:{config.ui.port}, PS5 tải file từ {pkg_host}")
        return
    config.ensure_dirs()
    asyncio.run(serve(config, pkg_host))
    log.info("Đã tắt PS5 PKG Hub.")


if __name__ == "__main__":
    main()

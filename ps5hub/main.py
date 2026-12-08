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
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ps5hub import __version__
from ps5hub.config import Config, ConfigError, load_config
from ps5hub.server.pkg_server import create_pkg_app

log = logging.getLogger("ps5hub")

STATIC_DIR = Path(__file__).parent / "web" / "static"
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


def create_ui_app(config: Config) -> FastAPI:
    """Management UI + API. T5 adds `app.include_router(...)` BEFORE the static mount below."""
    app = FastAPI(title="PS5 PKG Hub", version=__version__)
    app.state.config = config

    @app.middleware("http")
    async def local_only_guard(request: Request, call_next):
        # Host check blocks DNS-rebinding; Origin check blocks other websites in the same browser
        # from POSTing to this local API (CSRF). Both matter because the API controls the PS5.
        host = urlsplit(f"//{request.headers.get('host', '')}").hostname
        if not _is_loopback_host(host):
            return JSONResponse({"detail": "Host không hợp lệ"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in SAFE_METHODS and origin is not None:
            if not _is_loopback_host(urlsplit(origin).hostname):
                return JSONResponse({"detail": "Origin không hợp lệ"}, status_code=403)
        return await call_next(request)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "dpi_mode": config.ps5.dpi_mode}

    # --- T5: app.include_router(api_router, prefix="/api") goes here ---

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


async def serve(config: Config, pkg_host: str) -> None:
    ui_app = create_ui_app(config)
    # T5 replaces this resolver with catalog.get_by_token(token).path
    pkg_app = create_pkg_app(config, resolve_token=lambda token: None)

    ui_server = _ManagedServer(
        uvicorn.Config(ui_app, host=config.ui.host, port=config.ui.port, log_level="info")
    )
    pkg_server = _ManagedServer(
        uvicorn.Config(pkg_app, host=pkg_host, port=config.pkg_server.port, log_level="info")
    )

    log.info("Giao diện: http://%s:%d  (chỉ máy này truy cập được)", config.ui.host, config.ui.port)
    log.info(
        "Pkg server: http://%s:%d  (chỉ cho phép: %s + 127.0.0.1)",
        pkg_host,
        config.pkg_server.port,
        ", ".join(config.pkg_server.allowed_ips),
    )

    with _stop_on_signals([ui_server, pkg_server]):
        await asyncio.gather(ui_server.serve(), pkg_server.serve())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ps5hub", description="PS5 PKG Hub")
    parser.add_argument("--config", type=Path, default=None, help="đường dẫn config.toml")
    args = parser.parse_args(argv)

    # Windows consoles/redirects default to cp1252/cp437, which garbles Vietnamese messages.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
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
    config.ensure_dirs()
    asyncio.run(serve(config, pkg_host))
    log.info("Đã tắt PS5 PKG Hub.")


if __name__ == "__main__":
    main()

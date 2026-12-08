"""Pkg download server — the ONLY thing exposed on the LAN.

Runs as a separate uvicorn server bound to the PC's LAN IP (see main.py). It must expose nothing
but `GET/HEAD /pkg/{token}`: no management API, no UI.

TODO(T3):
- IP whitelist middleware: allow `config.pkg_server.is_allowed(ip)`, else 403 + log.
- `GET/HEAD /pkg/{token}` with full Range support (206/416/200), streamed in 1–4 MB chunks.
- Token → file mapping only through `TokenResolver` (never a path from the request).
- Log every request: client IP, range, bytes sent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from fastapi import FastAPI

from ps5hub.config import Config


class TokenResolver(Protocol):
    def __call__(self, token: str) -> Path | None:
        """Return the .pkg path for a download token, or None if unknown. Implemented by catalog (T5)."""
        ...


def create_pkg_app(config: Config, resolve_token: TokenResolver) -> FastAPI:
    app = FastAPI(title="PS5 PKG Hub — pkg server", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config = config
    app.state.resolve_token = resolve_token
    # T3: add whitelist middleware + /pkg/{token} routes here.
    return app


def build_download_url(host: str, port: int, token: str) -> str:
    """URL the PS5 will download from, e.g. http://192.168.1.10:8800/pkg/<token>."""
    return f"http://{host}:{port}/pkg/{token}"

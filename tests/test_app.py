from __future__ import annotations

from fastapi.testclient import TestClient

from ps5hub import __version__
from ps5hub.config import Config
from ps5hub.main import create_ui_app
from ps5hub.server.pkg_server import build_download_url, create_pkg_app

LOCAL = "http://127.0.0.1:8000"


def test_health_ok(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": __version__, "dpi_mode": "v2"}


def test_index_served(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    resp = client.get("/")
    assert resp.status_code == 200
    assert "PS5 PKG Hub" in resp.text


def test_localhost_name_allowed(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url="http://localhost:8000")
    assert client.get("/health").status_code == 200


def test_foreign_host_header_rejected(config: Config) -> None:
    """DNS-rebinding: a page on evil.example resolving to 127.0.0.1 still sends Host: evil.example."""
    client = TestClient(create_ui_app(config), base_url="http://evil.example:8000")
    assert client.get("/health").status_code == 403


def test_lan_host_header_rejected(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url="http://192.168.1.10:8000")
    assert client.get("/health").status_code == 403


def test_cross_origin_post_rejected(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    resp = client.post("/health", headers={"Origin": "http://evil.example"})
    assert resp.status_code == 403


def test_same_origin_post_passes_guard(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)
    resp = client.post("/health", headers={"Origin": LOCAL})
    assert resp.status_code != 403  # guard lets it through (405: /health is GET-only)


def test_pkg_app_has_no_management_routes(config: Config) -> None:
    """The LAN-facing server must not expose docs/openapi/health or any API."""
    client = TestClient(create_pkg_app(config, resolve_token=lambda t: None))
    for path in ("/docs", "/openapi.json", "/redoc", "/health", "/api/games"):
        assert client.get(path).status_code == 404, path


def test_build_download_url() -> None:
    assert build_download_url("192.168.1.10", 8800, "abc") == "http://192.168.1.10:8800/pkg/abc"

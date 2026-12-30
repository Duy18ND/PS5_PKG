"""Tests for Task T6 Web UI static assets, XSS safety, and API route alignment."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from ps5hub.config import Config
from ps5hub.main import STATIC_DIR, create_ui_app

LOCAL = "http://127.0.0.1:8000"


def test_static_assets_served(config: Config) -> None:
    client = TestClient(create_ui_app(config), base_url=LOCAL)

    index = client.get("/")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert "PS5 PKG Hub" in index.text
    assert "/style.css" in index.text
    assert "/app.js" in index.text

    css = client.get("/style.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]
    assert "--bg-canvas" in css.text

    js = client.get("/app.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert "/api/ps5/status" in js.text
    assert "/api/upload?name=" in js.text


def test_safety_checklist_present_in_html() -> None:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="safety-modal"' in html
    assert 'id="btn-open-safety"' in html
    checks = re.findall(r'class="safety-check"', html)
    assert len(checks) == 4  # user-confirmed items; "exploit/DPI" is checked by the tool itself
    assert 'id="safety-dpi-check"' in html
    for keyword in ("Auto-Update", "Rest Mode", "PSN", "etaHEN", "Sony"):
        assert keyword in html


def test_js_forbids_unsafe_html_sinks() -> None:
    """Metadata from PARAM.SFO is untrusted: the UI must never use innerHTML or eval."""
    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    # Strip comments so doc comments explaining the rule don't trip the check
    no_comments = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    no_comments = re.sub(r"//.*", "", no_comments)
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert forbidden not in no_comments, f"Không được dùng {forbidden} trong app.js"


def test_js_only_calls_real_api_endpoints() -> None:
    """Every /api/... endpoint referenced in app.js must exist in ps5hub/api/routes.py."""
    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    routes_py = (Path(__file__).resolve().parent.parent / "ps5hub" / "api" / "routes.py").read_text(encoding="utf-8")

    # Known route templates defined in routes.py
    expected_prefixes = (
        "/api/config",
        "/api/ps5/status",
        "/api/ps5/library",
        "/api/games",
        "/api/packages/",
        "/api/titles/",
        "/api/queue",
        "/api/logs",
        "/api/upload",
        "/api/catalog/unhide-all",
    )
    referenced = set(re.findall(r'"(/api/[^"]+)"', js))
    assert referenced, "Không tìm thấy endpoint /api/* nào trong app.js"
    for path in referenced:
        assert any(path.startswith(prefix) for prefix in expected_prefixes), f"Endpoint lạ: {path}"
    # Verify routes.py actually declares each core route
    for route_decl in (
        '@router.get("/config")',
        '@router.get("/ps5/status")',
        '@router.get("/games")',
        '@router.post("/packages/{package_id}/install")',
        '@router.post("/titles/{title_id}/install")',
        '@router.post("/packages/{package_id}/cancel")',
        '@router.post("/packages/{package_id}/rescan")',
        '@router.delete("/packages/{package_id}")',
        '@router.post("/packages/{package_id}/delete-file")',
        '@router.get("/ps5/library")',
        '@router.get("/queue")',
        '@router.post("/queue/pause")',
        '@router.post("/queue/resume")',
        '@router.get("/logs")',
        '@router.post("/upload")',
    ):
        assert route_decl in routes_py


def test_upload_uses_raw_body_xhr() -> None:
    """Upload must use XMLHttpRequest with raw File body (not multipart FormData) for progress."""
    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "new XMLHttpRequest()" in js
    assert "xhr.upload.onprogress" in js
    assert "xhr.send(file)" in js
    assert "FormData" not in js
    assert "confirm_missing_base" in js


def test_polling_skips_redundant_dom_rebuilds() -> None:
    """Polling must dedupe unchanged renders so focus and clicks aren't interrupted."""
    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "lastRenderKeys" in js
    assert '"sent"' in js


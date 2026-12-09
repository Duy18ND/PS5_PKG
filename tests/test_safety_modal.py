"""Safety checklist item 5 ("exploit + DPI running") is checked by the tool, not ticked by the user."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ps5hub import services as services_mod
from ps5hub.services import build_services

STATIC = Path(__file__).resolve().parent.parent / "ps5hub" / "web" / "static"


class _Dpi:
    def __init__(self) -> None:
        self.pings = 0
        self.online = False

    def ping(self) -> bool:
        self.pings += 1
        return self.online


@pytest.fixture
def svc(config, monkeypatch: pytest.MonkeyPatch):
    config.ensure_dirs()
    s = build_services(config, pkg_host="192.168.1.10", with_watcher=False)
    s.dpi = _Dpi()
    s.queue = None
    clock = [1000.0]
    monkeypatch.setattr(services_mod.time, "monotonic", lambda: clock[0])
    return s, clock


def test_refresh_sees_dpi_coming_online_quickly(svc) -> None:
    s, clock = svc
    assert s.ping_ps5() is False
    s.dpi.online = True  # user just started etaHEN
    clock[0] += 4  # older than the refresh limit, younger than the normal cache
    assert s.ping_ps5() is False  # normal poll: still cached
    assert s.ping_ps5(refresh=True) is True  # "Kiểm tra lại": fresh answer
    assert s.dpi.pings == 2


def test_refresh_cannot_flood_the_ps5(svc) -> None:
    s, clock = svc
    s.ping_ps5(refresh=True)
    for _ in range(20):
        clock[0] += 0.1
        s.ping_ps5(refresh=True)
    assert s.dpi.pings == 1  # at most one ping per PING_REFRESH_MIN_SECONDS
    clock[0] += services_mod.PING_REFRESH_MIN_SECONDS
    s.ping_ps5(refresh=True)
    assert s.dpi.pings == 2


def test_status_endpoint_accepts_refresh(svc) -> None:
    from fastapi.testclient import TestClient

    from ps5hub.main import create_ui_app

    s, clock = svc
    with TestClient(create_ui_app(s.config, s), base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/ps5/status").json()["online"] is False
        s.dpi.online = True
        clock[0] += 4
        assert client.get("/api/ps5/status?refresh=true").json()["online"] is True


def test_exploit_item_is_not_a_user_checkbox() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    manual = re.findall(r'class="safety-check"[^>]*data-key="([a-z_]+)"', html)
    assert manual == ["auto_update", "rest_mode", "block_sony", "no_psn"]
    auto = re.search(r'<input id="safety-dpi-check"[^>]*>', html, re.S)
    assert auto is not None and "disabled" in auto.group(0) and "safety-check" not in auto.group(0)
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '$("safety-dpi-check").checked = dpiState === "ok"' in js

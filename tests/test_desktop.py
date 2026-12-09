"""Desktop app (PS5PKGHub.exe) wiring: first-run config, single instance, servers start/stop."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from ps5hub import desktop
from ps5hub.config import load_config, parse_config


@pytest.fixture(autouse=True)
def no_ui(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(desktop, "message_box", lambda text, flags=0: shown.append(text) or 0)
    monkeypatch.setattr(desktop, "open_in_notepad", lambda path: None)
    return shown


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_first_run_creates_config_from_template(tmp_path: Path, no_ui: list[str]) -> None:
    path = tmp_path / "config.toml"
    assert desktop.ensure_config(path) is False  # user must set the PS5 IP first
    assert path.is_file()
    assert "Lần đầu chạy" in no_ui[0]
    cfg = load_config(path)  # the bundled template is a valid config
    assert cfg.ui.host == "127.0.0.1"
    assert cfg.ps5.dpi_v2_submit is not None and cfg.ps5.dpi_v2_submit.path == "/api/install"
    assert desktop.ensure_config(path) is True  # second run: keep the user's file


def test_config_path_next_to_exe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PS5HUB_CONFIG", raising=False)
    monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop.sys, "executable", str(tmp_path / "PS5PKGHub.exe"))
    assert desktop.config_path() == tmp_path.resolve() / "config.toml"


def test_second_instance_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raw_config: dict[str, Any], no_ui: list[str]) -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        raw_config["ui"]["port"] = busy.getsockname()[1]
        raw_config["pkg_server"]["bind_host"] = "127.0.0.1"
        cfg = parse_config(raw_config, base_dir=tmp_path)
        monkeypatch.setattr(desktop, "ensure_config", lambda path: True)
        monkeypatch.setattr(desktop, "load_config", lambda path: cfg)
        assert desktop.run() == 3
    assert "đang chạy" in no_ui[0]


def test_server_thread_starts_and_stops(tmp_path: Path, raw_config: dict[str, Any]) -> None:
    raw_config["ui"]["port"] = _free_port()
    raw_config["pkg_server"]["bind_host"] = "127.0.0.1"
    raw_config["pkg_server"]["port"] = _free_port()
    cfg = parse_config(raw_config, base_dir=tmp_path)
    cfg.ensure_dirs()
    server = desktop.ServerThread(cfg, "127.0.0.1")
    server.start()
    try:
        assert server.wait_started(15)
        assert desktop.port_in_use("127.0.0.1", cfg.ui.port)
        assert desktop.port_in_use("127.0.0.1", cfg.pkg_server.port)
    finally:
        server.stop()
    assert not server.is_alive()
    assert server.error is None
    assert not desktop.port_in_use("127.0.0.1", cfg.ui.port)

"""Desktop app (PS5PKGHub.exe) wiring: first-run config, single instance, servers start/stop."""

from __future__ import annotations

import contextlib
import os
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
    assert "đang bị chương trình khác dùng" in no_ui[0]
    if os.name == "nt":  # netstat names the program holding the port (here: the test process itself)
        assert f"PID {os.getpid()}" in no_ui[0]


def test_pkg_port_busy_is_named_before_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raw_config: dict[str, Any], no_ui: list[str]
) -> None:
    """Seen 2026-12-29: port 8800 taken, 8000 free → uvicorn failed seconds later with a vague box."""
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        raw_config["ui"]["port"] = _free_port()
        raw_config["pkg_server"]["bind_host"] = "127.0.0.1"
        raw_config["pkg_server"]["port"] = busy.getsockname()[1]
        cfg = parse_config(raw_config, base_dir=tmp_path)
        monkeypatch.setattr(desktop, "ensure_config", lambda path: True)
        monkeypatch.setattr(desktop, "load_config", lambda path: cfg)
        started = []
        monkeypatch.setattr(desktop, "ServerThread", lambda *a: started.append(a))
        assert desktop.run() == 3
    assert not started
    assert f"Cổng {cfg.pkg_server.port} (127.0.0.1)" in no_ui[0]


def test_port_problem_free_and_missing_ip() -> None:
    assert desktop.port_problem("127.0.0.1", _free_port()) is None
    # 192.0.2.1 (TEST-NET-1) is never assigned to this PC
    assert "không còn trên máy này" in desktop.port_problem("192.0.2.1", 8800)


def test_parse_netstat_listener() -> None:
    text = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1200
  TCP    127.0.0.1:8000         127.0.0.1:52000        ESTABLISHED     4000
  TCP    192.168.13.1:8800      192.168.13.2:50123     TIME_WAIT       0
  TCP    192.168.13.1:8800      0.0.0.0:0              ABHÖREN         3852
  TCP    0.0.0.0:9000           0.0.0.0:0              LISTENING       77
"""
    assert desktop.parse_netstat_listener(text, "192.168.13.1", 8800) == 3852
    assert desktop.parse_netstat_listener(text, "127.0.0.1", 9000) == 77  # bound on every IP
    assert desktop.parse_netstat_listener(text, "127.0.0.1", 8000) is None  # only a client connection
    assert desktop.parse_netstat_listener("", "127.0.0.1", 8000) is None


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_single_instance_mutex() -> None:
    name = f"Local\\PS5PKGHub-test-{os.getpid()}"
    with desktop.single_instance(name) as first:
        assert first
        with desktop.single_instance(name) as second:
            assert not second
    with desktop.single_instance(name) as again:  # released when the first app exits
        assert again


def test_second_launch_focuses_running_window(monkeypatch: pytest.MonkeyPatch, no_ui: list[str]) -> None:
    @contextlib.contextmanager
    def taken(name: str = "") -> Any:
        yield False

    monkeypatch.setattr(desktop, "single_instance", taken)
    monkeypatch.setattr(desktop, "_run", lambda: pytest.fail("must not start a second server"))
    monkeypatch.setattr(desktop, "focus_running_window", lambda: True)
    assert desktop.run() == 0
    assert no_ui == []
    monkeypatch.setattr(desktop, "focus_running_window", lambda: False)
    assert desktop.run() == 6
    assert "đang chạy" in no_ui[0]


def test_window_title_pattern() -> None:
    assert desktop._WINDOW_TITLE.match("PS5 PKG Hub 0.4.1")
    assert desktop._WINDOW_TITLE.match("PS5 PKG Hub")  # its message boxes
    assert not desktop._WINDOW_TITLE.match("PS5 PKG Hub - Microsoft Edge")
    assert not desktop._WINDOW_TITLE.match("PS5")


@pytest.mark.skipif(os.name != "nt", reason="Windows shortcuts")
def test_create_shortcuts(tmp_path: Path) -> None:
    exe = tmp_path / "app dir" / "PS5PKGHub.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    out = tmp_path / "Bàn làm việc"  # non-ASCII folder (Vietnamese Windows profile names)
    out.mkdir()
    created = desktop.create_shortcuts(exe, dirs=[out])
    lnk = out / desktop.SHORTCUT_NAME
    assert lnk.is_file()
    assert created == [lnk]
    assert b"PS5PKGHub.exe" in lnk.read_bytes() or "PS5PKGHub.exe".encode("utf-16-le") in lnk.read_bytes()


def test_first_run_frozen_offers_shortcut(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asked: list[str] = []
    made: list[Path] = []
    monkeypatch.setattr(desktop, "message_box", lambda text, flags=0: asked.append(text) or desktop._IDYES)
    monkeypatch.setattr(desktop, "create_shortcuts", lambda exe, dirs=None: made.append(exe) or [])
    monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop.sys, "executable", str(tmp_path / "PS5PKGHub.exe"))
    assert desktop.ensure_config(tmp_path / "config.toml") is False
    assert "lối tắt" in asked[0]
    assert made == [(tmp_path / "PS5PKGHub.exe").resolve()]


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

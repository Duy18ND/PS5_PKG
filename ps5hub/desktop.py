"""Desktop app (PS5PKGHub.exe): the same two servers as `python -m ps5hub`, shown in an app window.

- The window is WebView2 (built into Windows 10/11) pointed at the loopback UI: no browser, no new code
  path to the PS5 — every safety rule of main.py still applies (UI on 127.0.0.1, pkg server whitelist).
- config.toml, data/ and inbox/ live next to the .exe (portable). First run creates config.toml from
  the bundled template and asks the user to set the PS5 IP.
- The .exe has no console: errors go to message boxes and data/ps5hub.log.
- Closing the window stops both servers (a command already sent to the PS5 is not affected).
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import logging.handlers
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from ps5hub import __version__
from ps5hub.config import CONFIG_ENV_VAR, Config, ConfigError, load_config

log = logging.getLogger("ps5hub.desktop")

APP_TITLE = "PS5 PKG Hub"
START_TIMEOUT = 30.0
STOP_TIMEOUT = 10.0

_MB_OK = 0x0
_MB_YESNO = 0x4
_MB_ICONERROR = 0x10
_MB_ICONWARNING = 0x30
_MB_ICONINFO = 0x40
_IDYES = 6


def app_dir() -> Path:
    """Folder of the .exe (frozen) or the current folder (`python -m ps5hub.desktop`)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def bundled_file(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / name


def message_box(text: str, flags: int = _MB_OK | _MB_ICONINFO) -> int:
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, APP_TITLE, flags)
    except (AttributeError, OSError):  # not Windows (tests / dev)
        print(text, file=sys.stderr)
        return 0


def open_in_notepad(path: Path) -> None:
    notepad = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe"
    with contextlib.suppress(OSError):
        subprocess.Popen([str(notepad), str(path)])  # fixed program (absolute path), our own config file


def config_path() -> Path:
    env = os.environ.get(CONFIG_ENV_VAR)
    return Path(env) if env else app_dir() / "config.toml"


def ensure_config(path: Path) -> bool:
    """True if config.toml exists. Otherwise create it from the template and tell the user to edit it."""
    if path.is_file():
        return True
    template = bundled_file("config.example.toml")
    try:
        shutil.copyfile(template, path)
    except OSError as exc:
        message_box(f"Không tạo được {path}:\n{exc}", _MB_OK | _MB_ICONERROR)
        return False
    message_box(
        "Lần đầu chạy: đã tạo file cấu hình\n"
        f"{path}\n\n"
        "Notepad sẽ mở file này. Sửa dòng ip = \"…\" thành IP của PS5, lưu lại (Ctrl+S),\n"
        "rồi mở lại PS5 PKG Hub.\n\n"
        "Mẹo: để PS5PKGHub.exe trong một thư mục riêng — thư mục data\\ và inbox\\ sẽ được tạo cạnh nó.",
        _MB_OK | _MB_ICONINFO,
    )
    open_in_notepad(path)
    return False


def setup_logging(config: Config) -> None:
    handler = logging.handlers.RotatingFileHandler(
        config.paths.data_dir / "ps5hub.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex((host, port)) == 0


class ServerThread(threading.Thread):
    """Runs both uvicorn servers on their own event loop; `stop()` is safe from the UI thread."""

    def __init__(self, config: Config, pkg_host: str) -> None:
        super().__init__(name="ps5hub-servers", daemon=True)
        from ps5hub.main import build_servers  # heavy imports after the config checks

        self.config = config
        self.pkg_host = pkg_host
        self.servers = build_servers(config, pkg_host, log_config=None)
        self.error: BaseException | None = None

    def run(self) -> None:
        from ps5hub.main import run_servers

        try:
            asyncio.run(run_servers(self.config, self.pkg_host, self.servers))
        except SystemExit as exc:  # uvicorn reports "port already in use" this way; ends this thread only
            self.error = exc
            log.error("Server không khởi động được (mã %s)", exc.code)
            raise
        except Exception as exc:
            self.error = exc
            log.exception("Server dừng vì lỗi")

    @property
    def started(self) -> bool:
        return all(s.started for s in self.servers)

    def wait_started(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.started:
                return True
            if not self.is_alive():
                return False
            time.sleep(0.1)
        return False

    def stop(self) -> None:
        for s in self.servers:
            s.should_exit = True
        self.join(STOP_TIMEOUT)
        if self.is_alive():
            for s in self.servers:
                s.force_exit = True
            self.join(STOP_TIMEOUT)


def _config_error(text: str, path: Path) -> None:
    answer = message_box(f"{text}\n\nMở config.toml bằng Notepad để sửa?", _MB_YESNO | _MB_ICONWARNING)
    if answer == _IDYES:
        open_in_notepad(path)


def run() -> int:
    path = config_path()
    if not ensure_config(path):
        return 1
    try:
        config = load_config(path)
    except ConfigError as exc:
        _config_error(f"Lỗi cấu hình:\n{exc}", path)
        return 2
    try:
        pkg_host = config.pkg_server_host()
    except (ValueError, OSError) as exc:  # no LAN route to the PS5
        _config_error(
            "Không tìm được IP LAN của PC để PS5 tải file.\n"
            "Kiểm tra dây LAN / IP tĩnh và IP PS5 trong config.toml.\n\n"
            f"Chi tiết: {exc}",
            path,
        )
        return 2
    config.ensure_dirs()
    setup_logging(config)
    log.info("PS5 PKG Hub %s (app) — config %s", __version__, path)

    if port_in_use(config.ui.host, config.ui.port):
        message_box(
            f"Cổng {config.ui.port} đang bận: PS5 PKG Hub đã đang chạy (hoặc run.bat đang mở).\n"
            "Đóng bản kia trước rồi mở lại.",
            _MB_OK | _MB_ICONWARNING,
        )
        return 3

    server = ServerThread(config, pkg_host)
    server.start()
    if not server.wait_started(START_TIMEOUT):
        server.stop()
        detail = f"\n\nChi tiết: {server.error!r}" if server.error else ""
        message_box(
            "Không khởi động được server.\n"
            f"Cổng {config.ui.port} hoặc {config.pkg_server.port} có thể đang bị chương trình khác dùng,\n"
            f"hoặc IP {pkg_host} không còn trên máy này. Xem data\\ps5hub.log.{detail}",
            _MB_OK | _MB_ICONERROR,
        )
        return 4

    try:
        import webview

        webview.create_window(
            f"{APP_TITLE} {__version__}",
            f"http://{config.ui.host}:{config.ui.port}/",  # NOSONAR - loopback only (127.0.0.1)
            width=1320,
            height=860,
            min_size=(960, 640),
            text_select=True,
        )
        webview.start(gui="edgechromium", private_mode=True, debug=False)
    except Exception as exc:  # noqa: BLE001 - e.g. WebView2 runtime missing
        log.exception("Không mở được cửa sổ")
        message_box(
            "Không mở được cửa sổ app (cần Microsoft Edge WebView2 Runtime — Windows 10/11 thường có sẵn).\n"
            f"Chi tiết: {exc}",
            _MB_OK | _MB_ICONERROR,
        )
        return 5
    finally:
        log.info("Đang tắt server…")
        server.stop()
        log.info("Đã tắt PS5 PKG Hub.")
    return 0


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()

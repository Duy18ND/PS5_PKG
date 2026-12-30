"""Desktop app (PS5PKGHub.exe): the same two servers as `python -m ps5hub`, shown in an app window.

- The window is WebView2 (built into Windows 10/11) pointed at the loopback UI: no browser, no new code
  path to the PS5 — every safety rule of main.py still applies (UI on 127.0.0.1, pkg server whitelist).
- config.toml, data/ and inbox/ live next to the .exe (portable). First run creates config.toml from
  the bundled template and asks the user to set the PS5 IP.
- The .exe has no console: errors go to message boxes and data/ps5hub.log.
- Closing the window stops both servers (a command already sent to the PS5 is not affected).
- One instance only: opening the .exe again brings the running window to the front.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ctypes
import errno
import logging
import logging.handlers
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from ctypes import wintypes
from pathlib import Path

from ps5hub import __version__
from ps5hub.config import CONFIG_ENV_VAR, Config, ConfigError, load_config

log = logging.getLogger("ps5hub.desktop")

APP_TITLE = "PS5 PKG Hub"
START_TIMEOUT = 30.0
STOP_TIMEOUT = 10.0
MUTEX_NAME = "Local\\PS5PKGHub-single-instance"
SHORTCUT_NAME = f"{APP_TITLE}.lnk"
# The app window ("PS5 PKG Hub 0.4.1") or one of its message boxes ("PS5 PKG Hub"); not a browser tab.
_WINDOW_TITLE = re.compile(rf"^{re.escape(APP_TITLE)}( \d+\.\d+\.\d+\S*)?$")

_MB_OK = 0x0
_MB_YESNO = 0x4
_MB_ICONERROR = 0x10
_MB_ICONWARNING = 0x30
_MB_ICONINFO = 0x40
_IDYES = 6
_ERROR_ALREADY_EXISTS = 183
_SW_RESTORE = 9
_CREATE_NO_WINDOW = 0x08000000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ADDR_IN_USE = {errno.EADDRINUSE, 10048}  # WSAEADDRINUSE
_ADDR_NOT_AVAIL = {errno.EADDRNOTAVAIL, 10049}  # WSAEADDRNOTAVAIL: the IP is no longer on this PC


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
    text = (
        "Lần đầu chạy: đã tạo file cấu hình\n"
        f"{path}\n\n"
        "Notepad sẽ mở file này. Sửa dòng ip = \"…\" thành IP của PS5, lưu lại (Ctrl+S),\n"
        "rồi mở lại PS5 PKG Hub.\n\n"
        "Mẹo: để PS5PKGHub.exe trong một thư mục riêng — thư mục data\\ và inbox\\ sẽ được tạo cạnh nó."
    )
    if getattr(sys, "frozen", False):  # the .exe: offer a shortcut so the user can find the app again
        answer = message_box(
            text + "\n\nTạo lối tắt PS5 PKG Hub trên Desktop và Start Menu?", _MB_YESNO | _MB_ICONINFO
        )
        if answer == _IDYES:
            try:
                create_shortcuts(Path(sys.executable).resolve())
            except (OSError, subprocess.SubprocessError) as exc:
                message_box(f"Không tạo được lối tắt:\n{exc}", _MB_OK | _MB_ICONWARNING)
    else:
        message_box(text, _MB_OK | _MB_ICONINFO)
    open_in_notepad(path)
    return False


# Creates "<dir>\PS5 PKG Hub.lnk" → the .exe. Paths come in through environment variables (no quoting /
# injection issues); PS5HUB_LNK_DIRS empty → the user's Desktop and Start Menu\Programs.
# IShellLinkW, not WScript.Shell: WScript's shortcut converts paths to the ANSI code page and fails on
# Vietnamese folder names ("Bàn làm việc", "C:\Users\Dũng\…").
_SHORTCUT_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
try {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
public static class Ps5HubShortcut {
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class ShellLink { }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
    interface IShellLinkW {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int n, IntPtr fd, int flags);
        void GetIDList(out IntPtr pidl);
        void SetIDList(IntPtr pidl);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
        void GetHotkey(out short k);
        void SetHotkey(short k);
        void GetShowCmd(out int c);
        void SetShowCmd(int c);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n, out int i);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, int r);
        void Resolve(IntPtr hwnd, int flags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
    }
    public static void Save(string lnk, string exe, string dir, string description) {
        IShellLinkW link = (IShellLinkW)new ShellLink();
        link.SetPath(exe);
        link.SetWorkingDirectory(dir);
        link.SetIconLocation(exe, 0);
        link.SetDescription(description);
        ((IPersistFile)link).Save(lnk, true);
    }
}
'@
    $exe = $env:PS5HUB_EXE
    $dirs = @($env:PS5HUB_LNK_DIRS -split '\|' | Where-Object { $_ })
    if ($dirs.Count -eq 0) { $dirs = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) }
    foreach ($dir in $dirs) {
        $path = [IO.Path]::Combine($dir, $env:PS5HUB_LNK_NAME)
        [Ps5HubShortcut]::Save($path, $exe, [IO.Path]::GetDirectoryName($exe), 'PS5 PKG Hub - cai game PS4 (.pkg) len PS5 qua LAN')
        Write-Output $path
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
"""


def create_shortcuts(exe: Path, dirs: list[Path] | None = None) -> list[Path]:
    """Shortcuts to `exe` on the Desktop and in the Start Menu (or in `dirs`). Returns the .lnk paths."""
    if os.name != "nt":
        raise OSError("Lối tắt chỉ hỗ trợ trên Windows")
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    env = {
        **os.environ,
        "PS5HUB_EXE": str(exe),
        "PS5HUB_LNK_DIRS": "|".join(str(d) for d in dirs or []),
        "PS5HUB_LNK_NAME": SHORTCUT_NAME,
    }
    encoded = base64.b64encode(_SHORTCUT_SCRIPT.encode("utf-16-le")).decode("ascii")
    done = subprocess.run(  # fixed program (absolute path) and fixed script; data only via env
        [str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=_CREATE_NO_WINDOW,
    )
    if done.returncode != 0:
        raise OSError((done.stderr or done.stdout).strip() or f"PowerShell trả mã {done.returncode}")
    created = [Path(line.strip()) for line in done.stdout.splitlines() if line.strip()]
    log.info("Đã tạo lối tắt: %s", ", ".join(map(str, created)))
    return created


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


# ---------------------------------------------------------------- one instance only


@contextlib.contextmanager
def single_instance(name: str = MUTEX_NAME) -> Iterator[bool]:
    """True while this is the only running app (named mutex, released on exit). Always True off Windows."""
    if os.name != "nt":
        yield True
        return
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateMutexW(None, False, name)
    first = not (handle and ctypes.get_last_error() == _ERROR_ALREADY_EXISTS)
    try:
        yield first
    finally:
        if handle:
            kernel32.CloseHandle(handle)


def focus_running_window() -> bool:
    """Bring the running app's window (or its message box) to the front. False if none is visible."""
    if os.name != "nt":
        return False
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if 0 < length < 200:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if _WINDOW_TITLE.match(buf.value):
                    found.append(hwnd)
                    return False  # stop enumerating
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    return True


# ---------------------------------------------------------------- port diagnostics


def parse_netstat_listener(text: str, host: str, port: int) -> int | None:
    """PID listening on host:port (or on every IP) in `netstat -ano -p TCP` output; None if absent.

    Listening rows are recognised by their remote address 0.0.0.0:0 (the state word is localised).
    """
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP" or parts[2] not in ("0.0.0.0:0", "[::]:0"):
            continue
        local_ip, _, local_port = parts[1].rpartition(":")
        if local_port == str(port) and local_ip in (host, "0.0.0.0", "[::]") and parts[-1].isdigit():
            return int(parts[-1])
    return None


def _process_name(pid: int) -> str | None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        return Path(buf.value).name
    finally:
        kernel32.CloseHandle(handle)


def port_owner(host: str, port: int) -> str | None:
    """'python.exe (PID 1234)' for the program listening on host:port; None if unknown. Windows only."""
    if os.name != "nt":
        return None
    netstat = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "NETSTAT.EXE"
    try:
        out = subprocess.run(  # fixed program (absolute path), fixed arguments
            [str(netstat), "-ano", "-p", "TCP"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            creationflags=_CREATE_NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    pid = parse_netstat_listener(out, host, port)
    if pid is None:
        return None
    if pid == os.getpid():
        return f"chính tiến trình này (PID {pid})"
    return f"{_process_name(pid) or 'chương trình không rõ tên'} (PID {pid})"


def port_problem(host: str, port: int) -> str | None:
    """Why a server could not listen on host:port (same plain bind as uvicorn on Windows); None if free."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return None
        except OSError as exc:
            code = exc.winerror if getattr(exc, "winerror", None) else exc.errno
            if code in _ADDR_NOT_AVAIL:
                return (
                    f"IP {host} không còn trên máy này (rút dây LAN / đổi IP?).\n"
                    "Cắm lại dây LAN tới PS5 (IP tĩnh) rồi mở lại app."
                )
            if code not in _ADDR_IN_USE:
                return f"Không mở được cổng {port} trên {host}: {exc}"
    owner = port_owner(host, port)
    who = f": {owner}" if owner else ""
    return (
        f"Cổng {port} ({host}) đang bị chương trình khác dùng{who}.\n"
        "Nếu là PS5 PKG Hub / run.bat đang chạy ngầm: tắt nó (Task Manager → End task) rồi mở lại.\n"
        f"Nếu là chương trình khác: đổi port của mục tương ứng trong config.toml."
    )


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
    with single_instance() as first:
        if first:
            return _run()
    if focus_running_window():
        return 0
    message_box(
        "PS5 PKG Hub đang chạy (hoặc đang khởi động). Tìm cửa sổ của app trên thanh Taskbar.\n"
        "Không thấy cửa sổ: tắt PS5PKGHub.exe trong Task Manager rồi mở lại.",
        _MB_OK | _MB_ICONINFO,
    )
    return 6


def _run() -> int:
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

    # Checked before starting: otherwise uvicorn fails a few seconds later with only "error while binding".
    problem = port_problem(config.ui.host, config.ui.port) or port_problem(pkg_host, config.pkg_server.port)
    if problem:
        log.error("Không khởi động: %s", problem.replace("\n", " "))
        message_box(problem, _MB_OK | _MB_ICONWARNING)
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

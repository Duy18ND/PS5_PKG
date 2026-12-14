"""Read-only network diagnostics: why the PS5 could not download from the pkg server.

Two problems seen on real setups (direct LAN cable PS5 ↔ PC "Ethernet 2"):

1. Route changed: the pkg server binds ONE IP, chosen at startup on the route towards the PS5. If the
   app was opened while the cable was unplugged, that is the Wi-Fi IP; once the cable is back, DPI
   answers (ping OK) but the download URL points at an address the PS5 cannot reach.
   `route_problem()` is cheap (UDP connect, nothing is sent) and is checked before every install command.
2. Windows Firewall: Windows can reset the cable's network to "Public" (reconnect, driver or Windows
   update). With the Public profile's AllowInboundRules = False every inbound connection is dropped, so
   the PS5 fails with InstallByPackage 0x80431068 and our pkg server sees nothing.
   `collect_windows()` asks Windows (PowerShell Get-NetIPAddress / Get-NetConnectionProfile /
   Get-NetFirewallProfile — local queries only, no network, no admin, changes nothing) and
   `analyze()` turns the answer into warnings for the UI.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ps5hub.netutil import resolve_lan_ip

log = logging.getLogger("ps5hub.netdiag")

FIREWALL_HINT = "làm lại Bước 4 (Phần A) trong Hướng dẫn sử dụng"
POWERSHELL_TIMEOUT = 15.0
CACHE_SECONDS = 60.0
REFRESH_MIN_SECONDS = 5.0

# Local, read-only cmdlets. {ip} is a validated IP address literal (no quotes possible).
_PS_SCRIPT = """
$ErrorActionPreference = 'SilentlyContinue'
$o = @{}
$ip = Get-NetIPAddress -IPAddress '{ip}' | Select-Object -First 1
if ($ip) {
  $o.alias = [string]$ip.InterfaceAlias
  $o.prefix = [int]$ip.PrefixLength
  $p = Get-NetConnectionProfile -InterfaceIndex $ip.InterfaceIndex | Select-Object -First 1
  if ($p) { $o.category = [string]$p.NetworkCategory }
}
$o.profiles = @(Get-NetFirewallProfile | ForEach-Object {
  @{ name = [string]$_.Name; enabled = [string]$_.Enabled; allow = [string]$_.AllowInboundRules } })
$o | ConvertTo-Json -Compress -Depth 4
"""


def route_problem(pkg_host: str, ps5_ip: str, resolve: Callable[[str], str] = resolve_lan_ip) -> str | None:
    """None if the PC still reaches the PS5 through `pkg_host`, else why the PS5 cannot download."""
    try:
        current = resolve(ps5_ip)
    except (OSError, ValueError) as exc:
        return f"PC không còn đường mạng tới PS5 {ps5_ip} ({exc}) — dây LAN bị rút? Cắm lại rồi tắt/mở lại app."
    if current == pkg_host:
        return None
    return (
        f"Đường mạng tới PS5 đã đổi: PC giờ tới PS5 {ps5_ip} qua IP {current}, nhưng server phát file đang chạy "
        f"trên {pkg_host} (lúc mở app) → PS5 sẽ không tải được file. Tắt app rồi mở lại "
        "(thường do mở app khi dây LAN tới PS5 chưa cắm)."
    )


def _powershell() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def collect_windows(pkg_host: str) -> dict[str, Any] | None:
    """Raw facts from Windows about the adapter holding `pkg_host`; None if unavailable (not Windows...)."""
    if os.name != "nt":
        return None
    script = _PS_SCRIPT.replace("{ip}", str(ipaddress.ip_address(pkg_host)))
    try:
        proc = subprocess.run(  # NOSONAR - fixed absolute program, fixed read-only script, validated IP literal
            [str(_powershell()), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=POWERSHELL_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        data = json.loads(proc.stdout.strip() or "null")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        log.info("Không đọc được cấu hình mạng/Firewall của Windows: %s", exc)
        return None
    return data if isinstance(data, dict) else None


def _profile_name(category: str) -> str:
    return "Domain" if category.lower().startswith("domain") else category


def analyze(raw: dict[str, Any] | None, pkg_host: str, ps5_ip: str) -> list[str]:
    """Warnings (Vietnamese, for the UI) from collect_windows()' answer. Empty = nothing suspicious found."""
    if not raw:
        return []
    alias = raw.get("alias")
    if not alias:
        return [f"IP {pkg_host} của server phát file không còn trên card mạng nào của PC (dây LAN bị rút?) — "
                "cắm lại dây rồi tắt/mở lại app."]
    warnings: list[str] = []
    prefix = raw.get("prefix")
    if isinstance(prefix, int) and 0 < prefix <= 32 and ":" not in pkg_host:
        network = ipaddress.ip_network(f"{pkg_host}/{prefix}", strict=False)
        if ipaddress.ip_address(ps5_ip) not in network:
            # Wrong adapter (e.g. Wi-Fi): its firewall profile says nothing about the cable to the PS5.
            return [
                f"PS5 ({ps5_ip}) không cùng mạng với IP PC {pkg_host} (card '{alias}', {network}) — PS5 sẽ không tải "
                "được file. Kiểm tra dây LAN / IP tĩnh, rồi tắt/mở lại app."
            ]
    category = str(raw.get("category") or "")
    profiles = {str(p.get("name")): p for p in raw.get("profiles") or [] if isinstance(p, dict)}
    profile = profiles.get(_profile_name(category)) if category else None
    if profile and str(profile.get("enabled")).lower() == "true" and str(profile.get("allow")).lower() == "false":
        warnings.append(
            f"Windows Firewall đang chặn MỌI kết nối vào trên card '{alias}' (mạng {category}, "
            f"AllowInboundRules = False) → PS5 không tải được file (PS5 báo lỗi 0x80431068). Sửa: {FIREWALL_HINT} "
            f"(đặt '{alias}' về Private)."
        )
    elif category.lower() == "public":
        warnings.append(
            f"Card '{alias}' đang là mạng Public — Windows hay tự đổi về Public sau khi rút/cắm dây; luật Firewall "
            f"cho PS5 (Profile Private) khi đó không có tác dụng. Nếu PS5 không tải được file: {FIREWALL_HINT}."
        )
    return warnings


@dataclass
class NetworkDiagnostics:
    """Cached analyze(collect_windows()) — PowerShell takes ~1 s, so it runs in a background thread."""

    pkg_host: str
    ps5_ip: str
    check_route: bool = True  # False when the user pinned pkg_server.bind_host
    collect: Callable[[str], dict[str, Any] | None] = collect_windows
    clock: Callable[[], float] = time.monotonic
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _warnings: list[str] = field(default_factory=list)
    _checked_at: float | None = None
    _running: bool = False

    def warnings(self, *, refresh: bool = False) -> list[str]:
        """Last known Windows warnings + the live route check. Starts a background refresh when stale."""
        with self._lock:
            age = None if self._checked_at is None else self.clock() - self._checked_at
            stale = age is None or age >= (REFRESH_MIN_SECONDS if refresh else CACHE_SECONDS)
            if stale and not self._running:
                self._running = True
                threading.Thread(target=self.check_now, name="netdiag", daemon=True).start()
            result = list(self._warnings)
        route = route_problem(self.pkg_host, self.ps5_ip) if self.check_route else None
        return ([route] if route else []) + result

    def check_now(self) -> list[str]:
        try:
            found = analyze(self.collect(self.pkg_host), self.pkg_host, self.ps5_ip)
        except Exception:  # diagnostics must never break the app
            log.exception("Lỗi khi kiểm tra mạng")
            found = []
        with self._lock:
            if found and found != self._warnings:
                for w in found:
                    log.warning("Cảnh báo mạng: %s", w)
            self._warnings = found
            self._checked_at = self.clock()
            self._running = False
        return found

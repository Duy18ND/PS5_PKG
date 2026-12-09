"""Regression guard for safety rule #1: the app must never talk to the internet.

Scans every source/static file of the package, the helper scripts in tools/ and the launchers
(run.bat, config.example.toml) for URLs whose host is not loopback/LAN or a
template placeholder. Fails the build if, e.g., a CDN script or a Sony domain sneaks in.
"""

from __future__ import annotations

import re
from pathlib import Path

from ps5hub.netutil import is_lan_address

ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = ROOT / "ps5hub"
SCANNED_DIRS = (PACKAGE_DIR, ROOT / "tools", ROOT / "packaging")
SCANNED_FILES = (ROOT / "run.bat", ROOT / "config.example.toml")
SCANNED_SUFFIXES = {".py", ".html", ".js", ".css", ".json", ".toml", ".ps1", ".bat", ".cmd", ".spec"}
URL_RE = re.compile(r"""(?:https?|ftp|wss?)://([^/\s"'<>`)]+)""", re.IGNORECASE)
# XML namespaces are identifiers, not requests.
ALLOWED_HOSTS = {"localhost", "www.w3.org"}
FORBIDDEN_WORDS = ("playstation.net", "playstation.com", "sonyentertainmentnetwork", "sony.com", "sony.net")


def _host_ok(netloc: str) -> bool:
    host = netloc.rsplit("@", 1)[-1]
    host = re.sub(r":\d+$", "", host).strip("[]")
    if "{" in host or "<" in host or "%" in host:  # template placeholder like {host}, <IP_PS5>, %s
        return True
    return host.lower() in ALLOWED_HOSTS or is_lan_address(host)


def _scanned_files() -> list[Path]:
    files = [p for d in SCANNED_DIRS for p in d.rglob("*") if p.is_file()]
    files += [p for p in SCANNED_FILES if p.is_file()]
    return [p for p in files if p.suffix.lower() in SCANNED_SUFFIXES and "__pycache__" not in p.parts]


def test_scan_covers_tools_and_launchers() -> None:
    names = {p.relative_to(ROOT).as_posix() for p in _scanned_files()}
    assert {"run.bat", "tools/send_to_ps5.py", "tools/install_sendto.ps1", "ps5hub/web/static/app.js"} <= names


def test_no_external_urls_in_package() -> None:
    offenders: list[str] = []
    for path in _scanned_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in URL_RE.finditer(line):
                if not _host_ok(match.group(1)):
                    offenders.append(f"{path.relative_to(ROOT)}:{lineno}: {match.group(0)}")
            lowered = line.lower()
            for word in FORBIDDEN_WORDS:
                if word in lowered:
                    offenders.append(f"{path.relative_to(ROOT)}:{lineno}: chứa '{word}'")
    assert not offenders, "Phát hiện địa chỉ ra internet:\n" + "\n".join(offenders)


def test_scanner_catches_external_url() -> None:
    assert not _host_ok("cdn.jsdelivr.net")
    assert not _host_ok("8.8.8.8:53")
    assert _host_ok("192.168.1.10:8800")
    assert _host_ok("{host}:{port}")

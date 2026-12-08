"""Regression guard for safety rule #1: the app must never talk to the internet.

Scans every source/static file of the package for URLs whose host is not loopback/LAN or a
template placeholder. Fails the build if, e.g., a CDN script or a Sony domain sneaks in.
"""

from __future__ import annotations

import re
from pathlib import Path

from ps5hub.netutil import is_lan_address

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "ps5hub"
SCANNED_SUFFIXES = {".py", ".html", ".js", ".css", ".json", ".toml"}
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


def test_no_external_urls_in_package() -> None:
    offenders: list[str] = []
    for path in PACKAGE_DIR.rglob("*"):
        if path.suffix.lower() not in SCANNED_SUFFIXES or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in URL_RE.finditer(line):
                if not _host_ok(match.group(1)):
                    offenders.append(f"{path.relative_to(PACKAGE_DIR)}:{lineno}: {match.group(0)}")
            lowered = line.lower()
            for word in FORBIDDEN_WORDS:
                if word in lowered:
                    offenders.append(f"{path.relative_to(PACKAGE_DIR)}:{lineno}: chứa '{word}'")
    assert not offenders, "Phát hiện địa chỉ ra internet:\n" + "\n".join(offenders)


def test_scanner_catches_external_url() -> None:
    assert not _host_ok("cdn.jsdelivr.net")
    assert not _host_ok("8.8.8.8:53")
    assert _host_ok("192.168.1.10:8800")
    assert _host_ok("{host}:{port}")

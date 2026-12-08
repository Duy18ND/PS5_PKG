"""LAN-only network helpers.

Safety rule: nothing here may reach the internet. Every address that leaves this module has
passed `is_lan_address`.
"""

from __future__ import annotations

import ipaddress
import socket


def is_lan_address(value: str) -> bool:
    """True for private (RFC 1918 etc.) or loopback IPv4/IPv6 addresses.

    Rejects public addresses, unspecified (0.0.0.0 / ::), multicast and hostnames.
    """
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return False
    if addr.is_unspecified or addr.is_multicast or addr.is_link_local:
        return False
    return addr.is_loopback or addr.is_private


def resolve_lan_ip(target_ip: str) -> str:
    """Return this PC's own IP on the route towards `target_ip` (normally the PS5).

    Uses a UDP socket `connect`, which only selects a route: no packet is sent.
    `target_ip` must itself be a LAN address so the chosen interface is a LAN one.
    """
    if not is_lan_address(target_ip):
        raise ValueError(f"{target_ip!r} không phải IP LAN/loopback")
    family = socket.AF_INET6 if ":" in target_ip else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.connect((target_ip, 9))  # port is irrelevant; nothing is transmitted
        local_ip = sock.getsockname()[0]
    if not is_lan_address(local_ip):
        raise ValueError(f"IP cục bộ tìm được ({local_ip}) không phải IP LAN")
    return local_ip

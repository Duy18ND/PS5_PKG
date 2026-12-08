from __future__ import annotations

import pytest

from ps5hub.netutil import is_lan_address, resolve_lan_ip


@pytest.mark.parametrize("ip", ["192.168.1.50", "10.0.0.2", "172.16.5.4", "127.0.0.1", "::1"])
def test_lan_addresses(ip: str) -> None:
    assert is_lan_address(ip)


@pytest.mark.parametrize("ip", ["8.8.8.8", "0.0.0.0", "::", "224.0.0.1", "169.254.1.1", "ps5", ""])
def test_non_lan_addresses(ip: str) -> None:
    assert not is_lan_address(ip)


def test_resolve_lan_ip_loopback() -> None:
    assert resolve_lan_ip("127.0.0.1") == "127.0.0.1"


def test_resolve_lan_ip_refuses_public_target() -> None:
    with pytest.raises(ValueError):
        resolve_lan_ip("8.8.8.8")

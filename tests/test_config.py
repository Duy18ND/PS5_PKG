from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ps5hub.config import ConfigError, load_config, parse_config

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_example_config_is_valid() -> None:
    cfg = load_config(PROJECT_ROOT / "config.example.toml")
    assert cfg.ps5.dpi_mode == "v2"
    assert cfg.ui.host == "127.0.0.1"
    assert cfg.pkg_server.bind_host == "auto"
    assert cfg.install.auto_install is False


def test_paths_relative_to_config_dir(tmp_path: Path, raw_config: dict[str, Any]) -> None:
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert cfg.paths.inbox_dir == (tmp_path / "inbox").resolve()
    assert cfg.paths.db_path == (tmp_path / "data" / "ps5hub.sqlite3").resolve()
    cfg.ensure_dirs()
    assert cfg.paths.icons_dir.is_dir()


def test_missing_file_message(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="config.example.toml"):
        load_config(tmp_path / "nope.toml")


def test_bad_toml(tmp_path: Path) -> None:
    p = tmp_path / "config.toml"
    p.write_text("[ps5\nip=", encoding="utf-8")
    with pytest.raises(ConfigError, match="TOML"):
        load_config(p)


def test_ps5_ip_always_allowed(tmp_path: Path, raw_config: dict[str, Any]) -> None:
    raw_config["pkg_server"]["allowed_ips"] = ["192.168.1.60", "192.168.1.50"]
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert cfg.pkg_server.allowed_ips == ("192.168.1.50", "192.168.1.60")
    assert cfg.pkg_server.is_allowed("192.168.1.50")
    assert cfg.pkg_server.is_allowed("127.0.0.1")
    assert not cfg.pkg_server.is_allowed("192.168.1.99")
    assert not cfg.pkg_server.is_allowed("not-an-ip")


@pytest.mark.parametrize(
    ("section", "key", "value", "match"),
    [
        ("ps5", "ip", "8.8.8.8", "IP LAN"),
        ("ps5", "ip", "ps5.local", "IP LAN"),
        ("ps5", "dpi_mode", "v3", "dpi_mode"),
        ("ps5", "dpi_v2_port", 70000, "cổng"),
        ("ps5", "dpi_timeout", 0, "> 0"),
        ("ui", "host", "0.0.0.0", "127.0.0.1"),
        ("ui", "host", "192.168.1.10", "127.0.0.1"),
        ("pkg_server", "bind_host", "0.0.0.0", "0.0.0.0"),
        ("pkg_server", "bind_host", "1.2.3.4", "IP public"),
        ("pkg_server", "allowed_ips", ["1.1.1.1"], "không phải IP LAN"),
        ("pkg_server", "allowed_ips", "192.168.1.5", "danh sách"),
        ("pkg_server", "port", 8000, "khác ui.port"),
        ("install", "min_gap_seconds", -1, ">= 0"),
        ("install", "auto_install", "yes", "true/false"),
        ("watcher", "stable_seconds", 0, "> 0"),
    ],
)
def test_rejects_unsafe_or_invalid(
    tmp_path: Path, raw_config: dict[str, Any], section: str, key: str, value: Any, match: str
) -> None:
    raw_config[section][key] = value
    with pytest.raises(ConfigError, match=match):
        parse_config(raw_config, base_dir=tmp_path)


def test_ps5_ip_required(tmp_path: Path, raw_config: dict[str, Any]) -> None:
    del raw_config["ps5"]["ip"]
    with pytest.raises(ConfigError, match="ps5.ip"):
        parse_config(raw_config, base_dir=tmp_path)


def test_auto_bind_host_resolves_for_loopback_ps5(tmp_path: Path, raw_config: dict[str, Any]) -> None:
    raw_config["ps5"]["ip"] = "127.0.0.1"
    raw_config["pkg_server"]["bind_host"] = "auto"
    cfg = parse_config(raw_config, base_dir=tmp_path)
    assert cfg.pkg_server_host() == "127.0.0.1"


def test_load_config_accepts_utf8_bom(tmp_path: Path) -> None:
    """Windows Notepad / PowerShell 5.1 may save config.toml with a UTF-8 BOM."""
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_bytes(b"\xef\xbb\xbf[ps5]\nip = \"192.168.13.2\"\n")
    cfg = load_config(cfg_path)
    assert cfg.ps5.ip == "192.168.13.2"

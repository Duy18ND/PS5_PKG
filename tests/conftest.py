from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from ps5hub.config import Config, parse_config

BASE_RAW: dict[str, Any] = {
    "ps5": {"ip": "192.168.1.50", "dpi_mode": "v2"},
    "ui": {"host": "127.0.0.1", "port": 8000},
    "pkg_server": {"bind_host": "192.168.1.10", "port": 8800, "allowed_ips": []},
    "install": {"min_gap_seconds": 5.0, "auto_install": False},
    "paths": {"inbox_dir": "inbox", "data_dir": "data"},
    "watcher": {"stable_seconds": 5.0},
}


@pytest.fixture
def raw_config() -> dict[str, Any]:
    """A fresh, valid raw config dict that a test may mutate."""
    return copy.deepcopy(BASE_RAW)


@pytest.fixture
def config(tmp_path: Path, raw_config: dict[str, Any]) -> Config:
    return parse_config(raw_config, base_dir=tmp_path)

"""Pick the DPI client from config."""

from __future__ import annotations

from ps5hub.config import Config
from ps5hub.dpi.base import DpiClient
from ps5hub.dpi.v1 import DpiV1Client
from ps5hub.dpi.v2 import DpiV2Client


def create_dpi_client(config: Config) -> DpiClient:
    p = config.ps5
    if p.dpi_mode == "v1":
        return DpiV1Client(p.ip, p.dpi_v1_port, p.dpi_timeout)
    if p.dpi_mode == "v2":
        return DpiV2Client(p.ip, p.dpi_v2_port, p.dpi_timeout, p.dpi_v2_submit)
    raise ValueError(f"dpi_mode không hợp lệ: {p.dpi_mode!r}")

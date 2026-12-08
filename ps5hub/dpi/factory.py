"""Pick the DPI client from config. TODO(T4): implement DpiV1Client / DpiV2Client."""

from __future__ import annotations

from ps5hub.config import Config
from ps5hub.dpi.base import DpiClient


def create_dpi_client(config: Config) -> DpiClient:
    raise NotImplementedError(f"T4: DPI client for mode {config.ps5.dpi_mode!r}")

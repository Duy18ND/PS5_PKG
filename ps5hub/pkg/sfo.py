"""PARAM.SFO (little-endian, magic b"\\0PSF") reader. TODO(T2)."""

from __future__ import annotations


class SfoParseError(Exception):
    pass


def parse_sfo(data: bytes) -> dict[str, str | int]:
    """Return every key of a PARAM.SFO blob: utf-8 entries as str, int32 entries as int."""
    raise NotImplementedError("T2: parse_sfo")

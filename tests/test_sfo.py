from __future__ import annotations

import struct

import pytest

from ps5hub.pkg.sfo import SfoParseError, parse_sfo
from tests.pkgbuilder import build_sfo, default_sfo


def test_parse_all_types() -> None:
    sfo = parse_sfo(build_sfo(default_sfo()))
    assert sfo["TITLE"] == "Test Game ✓"
    assert sfo["TITLE_ID"] == "CUSA12345"
    assert sfo["CATEGORY"] == "gd"
    assert sfo["APP_VER"] == "01.00"
    assert sfo["SYSTEM_VER"] == 0x05050000


def test_utf8_special_without_nul() -> None:
    sfo = parse_sfo(build_sfo({"X": (0x0004, b"abc")}))
    assert sfo["X"] == "abc"


def test_unknown_format_skipped() -> None:
    sfo = parse_sfo(build_sfo({"ODD": (0x9999, b"zz"), "TITLE": "ok"}))
    assert sfo == {"TITLE": "ok"}


def test_bad_magic() -> None:
    blob = bytearray(build_sfo(default_sfo()))
    blob[0:4] = b"XPSF"
    with pytest.raises(SfoParseError, match="magic"):
        parse_sfo(bytes(blob))


def test_too_short() -> None:
    with pytest.raises(SfoParseError):
        parse_sfo(b"\x00PSF")


def test_truncated_data() -> None:
    blob = build_sfo(default_sfo())
    with pytest.raises(SfoParseError):
        parse_sfo(blob[:-8])


def test_absurd_entry_count() -> None:
    blob = bytearray(build_sfo(default_sfo()))
    struct.pack_into("<I", blob, 0x10, 100_000)
    with pytest.raises(SfoParseError, match="bất thường"):
        parse_sfo(bytes(blob))


def test_int32_with_wrong_length() -> None:
    with pytest.raises(SfoParseError, match="int32"):
        parse_sfo(build_sfo({"SYSTEM_VER": (0x0404, b"\x01\x02")}))

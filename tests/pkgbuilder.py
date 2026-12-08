"""Build small synthetic PS4 .pkg / PARAM.SFO blobs for tests (same layout ps5hub.pkg reads)."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)

SfoValue = str | int | tuple[int, bytes]  # tuple = (raw data_fmt, raw bytes) for odd cases


def build_sfo(values: dict[str, SfoValue]) -> bytes:
    keys = b""
    data = b""
    index = b""
    for key, value in values.items():
        key_off = len(keys)
        keys += key.encode("ascii") + b"\x00"
        if isinstance(value, tuple):
            fmt, raw = value
            max_len = len(raw)
        elif isinstance(value, int):
            fmt, raw, max_len = 0x0404, struct.pack("<I", value), 4
        else:
            fmt = 0x0204
            raw = value.encode("utf-8") + b"\x00"
            max_len = (len(raw) + 3) // 4 * 4
        data_off = len(data)
        data += raw.ljust(max_len, b"\x00")
        index += struct.pack("<HHIII", key_off, fmt, len(raw), max_len, data_off)
    keys = keys.ljust((len(keys) + 3) // 4 * 4, b"\x00")
    key_start = 0x14 + len(index)
    data_start = key_start + len(keys)
    header = struct.pack("<4sIIII", b"\x00PSF", 0x0101, key_start, data_start, len(values))
    return header + index + keys + data


def default_sfo(**overrides: SfoValue) -> dict[str, SfoValue]:
    values: dict[str, SfoValue] = {
        "APP_VER": "01.00",
        "CATEGORY": "gd",
        "CONTENT_ID": "UP0000-CUSA12345_00-TESTGAME00000000",
        "SYSTEM_VER": 0x05050000,
        "TITLE": "Test Game ✓",
        "TITLE_ID": "CUSA12345",
        "VERSION": "01.00",
    }
    values.update(overrides)
    return values


@dataclass
class PkgEntry:
    id: int
    data: bytes
    flags1: int = 0


@dataclass
class PkgSpec:
    content_id: str = "UP0000-CUSA12345_00-TESTGAME00000000"
    entries: list[PkgEntry] = field(default_factory=list)
    package_size: int | None = None  # None → real total length; 0 → field left empty
    pfs_size: int = 0x100  # fake "game data" appended after entries
    magic: bytes = b"\x7fCNT"

    @classmethod
    def game(cls, sfo: dict[str, SfoValue] | None = None, icon: bytes | None = TINY_PNG, **kw) -> PkgSpec:
        entries = [PkgEntry(0x1000, build_sfo(sfo or default_sfo()))]
        if icon is not None:
            entries.append(PkgEntry(0x1200, icon))
        return cls(entries=entries, **kw)


HEADER_LEN = 0x1000
TABLE_OFFSET = 0x1000


def build_pkg(spec: PkgSpec) -> bytes:
    table_len = len(spec.entries) * 32
    body_offset = TABLE_OFFSET
    cursor = TABLE_OFFSET + table_len
    table = b""
    blobs = b""
    for e in spec.entries:
        table += struct.pack(">IIIIIIQ", e.id, 0, e.flags1, 0, cursor, len(e.data), 0)
        blobs += e.data
        cursor += len(e.data)
    body_size = cursor - body_offset
    pfs_offset = cursor
    total = pfs_offset + spec.pfs_size
    package_size = total if spec.package_size is None else spec.package_size

    header = bytearray(HEADER_LEN)
    header[0:4] = spec.magic
    struct.pack_into(">I", header, 0x10, len(spec.entries))
    struct.pack_into(">H", header, 0x16, len(spec.entries))
    struct.pack_into(">I", header, 0x18, TABLE_OFFSET)
    struct.pack_into(">QQ", header, 0x20, body_offset, body_size)
    cid = spec.content_id.encode("ascii")[:0x24]
    header[0x40 : 0x40 + len(cid)] = cid
    struct.pack_into(">QQ", header, 0x410, pfs_offset, spec.pfs_size)
    struct.pack_into(">Q", header, 0x430, package_size)
    return bytes(header) + table + blobs + b"\xaa" * spec.pfs_size

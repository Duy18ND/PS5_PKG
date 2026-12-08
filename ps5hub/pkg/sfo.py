"""PARAM.SFO reader.

Layout (little-endian), per public documentation (psdevwiki "PARAM.SFO"):

    header, 0x14 bytes
      0x00 u32 magic            = b"\\0PSF"
      0x04 u32 version          (0x0101 on PS4)
      0x08 u32 key_table_start  offset of the key-name table
      0x0C u32 data_table_start offset of the value table
      0x10 u32 tables_entries   number of index entries
    index table at 0x14, tables_entries × 16 bytes
      0x00 u16 key_offset       relative to key_table_start, NUL-terminated ASCII
      0x02 u16 data_fmt         0x0004 utf8 (no NUL), 0x0204 utf8 NUL-terminated, 0x0404 int32
      0x04 u32 data_len         bytes actually used
      0x08 u32 data_max_len     bytes reserved
      0x0C u32 data_offset      relative to data_table_start
"""

from __future__ import annotations

import struct

SFO_MAGIC = b"\x00PSF"
HEADER = struct.Struct("<4sIIII")
INDEX_ENTRY = struct.Struct("<HHIII")

FMT_UTF8_SPECIAL = 0x0004
FMT_UTF8 = 0x0204
FMT_INT32 = 0x0404

MAX_ENTRIES = 1024  # real PS4 SFOs have a few dozen keys; guards against garbage input


class SfoParseError(Exception):
    pass


def parse_sfo(data: bytes) -> dict[str, str | int]:
    """Return every key of a PARAM.SFO blob: utf-8 entries as str, int32 entries as int.

    Entries with an unknown data_fmt are skipped (not an error).
    """
    if len(data) < HEADER.size:
        raise SfoParseError("PARAM.SFO quá ngắn")
    magic, _version, key_start, data_start, count = HEADER.unpack_from(data, 0)
    if magic != SFO_MAGIC:
        raise SfoParseError(f"PARAM.SFO sai magic: {magic!r}")
    if count > MAX_ENTRIES:
        raise SfoParseError(f"PARAM.SFO có số entry bất thường: {count}")
    if HEADER.size + count * INDEX_ENTRY.size > len(data) or key_start > len(data) or data_start > len(data):
        raise SfoParseError("PARAM.SFO bị cắt cụt (bảng index/key/data vượt quá kích thước)")

    result: dict[str, str | int] = {}
    for i in range(count):
        key_off, fmt, length, max_len, data_off = INDEX_ENTRY.unpack_from(data, HEADER.size + i * INDEX_ENTRY.size)
        key = _read_key(data, key_start + key_off)
        start = data_start + data_off
        if length > max_len or start + length > len(data):
            raise SfoParseError(f"PARAM.SFO: giá trị của {key!r} vượt ra ngoài dữ liệu")
        raw = data[start : start + length]
        if fmt == FMT_INT32:
            if length != 4:
                raise SfoParseError(f"PARAM.SFO: {key!r} là int32 nhưng dài {length} byte")
            result[key] = struct.unpack("<I", raw)[0]
        elif fmt in (FMT_UTF8, FMT_UTF8_SPECIAL):
            result[key] = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        # other formats: ignore
    return result


def _read_key(data: bytes, offset: int) -> str:
    if offset >= len(data):
        raise SfoParseError("PARAM.SFO: key nằm ngoài dữ liệu")
    end = data.find(b"\x00", offset)
    if end == -1:
        raise SfoParseError("PARAM.SFO: key không có ký tự kết thúc")
    return data[offset:end].decode("ascii", errors="replace")

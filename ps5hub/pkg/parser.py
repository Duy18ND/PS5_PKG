"""PS4 .pkg metadata reader — reads only the header, entry table, PARAM.SFO and ICON0.PNG.

Format (big-endian), per public documentation (psdevwiki "PKG files", LibOrbisPkg):

    header
      0x000 u32  magic               = 0x7F434E54 (b"\\x7fCNT")
      0x010 u32  entry_count         entries in the entry table
      0x018 u32  table_offset        absolute file offset of the entry table
      0x020 u64  body_offset         \\  "body" = the entry data region
      0x028 u64  body_size           /
      0x040 char content_id[0x24]    e.g. "UP0000-CUSA00000_00-XXXXXXXXXXXXXXXX"
      0x410 u64  pfs_image_offset    \\  the (encrypted) game data image
      0x418 u64  pfs_image_size      /
      0x430 u64  package_size        total .pkg size in bytes
    entry table at table_offset, entry_count × 32 bytes
      0x00 u32 id      0x1000 = param.sfo, 0x1200 = icon0.png
      0x04 u32 filename_offset
      0x08 u32 flags1  bit 31 (0x80000000) = encrypted
      0x0C u32 flags2
      0x10 u32 offset  absolute file offset of the data
      0x14 u32 size
      0x18 u64 padding

Đã xác minh 2026-12-08 trên 1 fPKG homebrew thật (PS5-Xplorer.pkg, 81 264 640 byte, 23 entry):
  - package_size @0x430 == kích thước file thật.
  - param.sfo (0x1000) / icon0.png (0x1200) không mã hóa (flags1 = 0); icon là PNG 512×512.
CẦN XÁC MINH thêm: pkg game lớn (base/update/DLC 50 GB+) — cùng định dạng, nhưng chưa có file để thử.

Nothing here decrypts anything. Never reads more than the regions above: safe on 50 GB+ files.
"""

from __future__ import annotations

import hashlib
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from ps5hub.models import PkgInfo, PkgKind
from ps5hub.pkg.sfo import SfoParseError, parse_sfo

PKG_MAGIC = b"\x7fCNT"
PS5_PKG_MAGIC = b"\x7fFIH"  # native PS5 pkg — different, encrypted format; not supported
HEADER_SIZE = 0x440  # we read up to package_size (0x430 + 8); real headers are 0x1000
ENTRY = struct.Struct(">IIIIIIQ")
ENTRY_ID_PARAM_SFO = 0x1000
ENTRY_ID_ICON0 = 0x1200
FLAG_ENCRYPTED = 0x80000000

MAX_ENTRIES = 10_000  # real pkgs have tens–hundreds of entries
MAX_SFO_SIZE = 1 * 1024 * 1024  # PARAM.SFO is a few KB
MAX_ICON_SIZE = 8 * 1024 * 1024  # ICON0.PNG is 512×512, well under 1 MB
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PkgParseError(Exception):
    """File is not a valid PS4 pkg (bad magic, truncated table, missing PARAM.SFO, ...)."""


class PkgIncompleteError(PkgParseError):
    """File is smaller than the size declared in its header — most likely still being copied."""


@dataclass(frozen=True)
class _Header:
    entry_count: int
    table_offset: int
    content_id: str
    declared_size: int | None


@dataclass(frozen=True)
class _Entry:
    id: int
    flags1: int
    offset: int
    size: int

    @property
    def encrypted(self) -> bool:
        return bool(self.flags1 & FLAG_ENCRYPTED)


def parse_pkg(path: Path) -> PkgInfo:
    """Read metadata of a PS4 .pkg without extracting it.

    Raises PkgIncompleteError if the file looks partially copied, PkgParseError for anything else
    (including "file not found" / "cannot open").
    """
    path = Path(path)
    try:
        file_size = path.stat().st_size
        f = path.open("rb")
    except OSError as exc:
        raise PkgParseError(f"Không mở được file {path.name}: {exc.strerror or exc}") from exc

    with f:
        header = _read_header(f, file_size)
        if header.declared_size is not None and file_size < header.declared_size:
            raise PkgIncompleteError(
                f"File chưa đủ: {file_size:,} / {header.declared_size:,} byte (đang chép dở?)"
            )
        size_known = header.declared_size is not None
        entries = _read_entries(f, header, file_size, size_known)

        sfo_entry = entries.get(ENTRY_ID_PARAM_SFO)
        if sfo_entry is None:
            raise PkgParseError("Gói không có PARAM.SFO (entry 0x1000)")
        if sfo_entry.encrypted:
            raise PkgParseError("PARAM.SFO bị mã hóa — không đọc được thông tin gói")
        if sfo_entry.size > MAX_SFO_SIZE:
            raise PkgParseError(f"PARAM.SFO lớn bất thường: {sfo_entry.size} byte")
        try:
            sfo = parse_sfo(_read_at(f, sfo_entry.offset, sfo_entry.size, file_size, "PARAM.SFO", size_known))
        except SfoParseError as exc:
            raise PkgParseError(str(exc)) from exc

        icon_png = _read_icon(f, entries.get(ENTRY_ID_ICON0), file_size, size_known)

    return _build_info(header, sfo, icon_png, file_size)


def debug_dump(path: Path) -> dict[str, object]:
    """Raw header fields, entry table and full PARAM.SFO — for checking real files against the format
    assumptions above (tools/inspect_pkg.py --raw). Not used by the app."""
    path = Path(path)
    file_size = path.stat().st_size
    with path.open("rb") as f:
        data = f.read(HEADER_SIZE)
        if data[:4] != PKG_MAGIC or len(data) < HEADER_SIZE:
            raise PkgParseError("Không phải file PKG PS4 hoặc header bị cắt")
        header = _read_header_fields(data)
        table_offset, count = header["table_offset"], header["entry_count"]
        f.seek(table_offset)
        table = f.read(min(count, MAX_ENTRIES) * ENTRY.size)
        entries = []
        sfo: dict[str, str | int] | str | None = None
        for i in range(len(table) // ENTRY.size):
            eid, name_off, flags1, flags2, offset, size, _ = ENTRY.unpack_from(table, i * ENTRY.size)
            entries.append(
                {"id": f"0x{eid:04X}", "flags1": f"0x{flags1:08X}", "flags2": f"0x{flags2:08X}",
                 "encrypted": bool(flags1 & FLAG_ENCRYPTED), "offset": offset, "size": size}
            )
            if eid == ENTRY_ID_PARAM_SFO and sfo is None:
                if flags1 & FLAG_ENCRYPTED:
                    sfo = "encrypted"
                elif size <= MAX_SFO_SIZE and offset + size <= file_size:
                    f.seek(offset)
                    try:
                        sfo = parse_sfo(f.read(size))
                    except SfoParseError as exc:
                        sfo = f"error: {exc}"
    return {"file_size": file_size, "header": header, "entries": entries, "param_sfo": sfo}


def sha256_file(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    """Hex SHA-256 of a file, streamed in chunks. Slow on big files: call lazily."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        while chunk := f.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------- internals


def _read_header_fields(data: bytes) -> dict[str, int | str]:
    (entry_count,) = struct.unpack_from(">I", data, 0x10)
    (table_offset,) = struct.unpack_from(">I", data, 0x18)
    body_offset, body_size = struct.unpack_from(">QQ", data, 0x20)
    pfs_offset, pfs_size = struct.unpack_from(">QQ", data, 0x410)
    (package_size,) = struct.unpack_from(">Q", data, 0x430)
    content_id = data[0x40:0x64].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
    return {
        "entry_count": entry_count,
        "table_offset": table_offset,
        "body_offset": body_offset,
        "body_size": body_size,
        "content_id": content_id,
        "pfs_image_offset": pfs_offset,
        "pfs_image_size": pfs_size,
        "package_size": package_size,
    }


def _read_header(f: BinaryIO, file_size: int) -> _Header:
    data = f.read(HEADER_SIZE)
    if data[:4] == PS5_PKG_MAGIC:
        raise PkgParseError("Đây là PKG định dạng PS5 (\\x7fFIH) — tool chỉ hỗ trợ PKG PS4 (\\x7fCNT)")
    if len(data) < 4 or data[:4] != PKG_MAGIC:
        raise PkgParseError("Không phải file PKG PS4 (sai magic \\x7fCNT)")
    if len(data) < HEADER_SIZE:
        raise PkgIncompleteError(f"File chỉ có {file_size} byte, chưa đủ header PKG (đang chép dở?)")

    h = _read_header_fields(data)
    entry_count = int(h["entry_count"])
    if entry_count == 0 or entry_count > MAX_ENTRIES:
        raise PkgParseError(f"Số entry bất thường trong header: {entry_count}")

    # package_size is authoritative when present; otherwise the end of the furthest known region.
    # CẦN XÁC MINH: fallback is a lower bound only (there may be data after these regions).
    if h["package_size"]:
        declared: int | None = int(h["package_size"])
    else:
        regions_end = max(int(h["body_offset"]) + int(h["body_size"]), int(h["pfs_image_offset"]) + int(h["pfs_image_size"]))
        declared = regions_end or None

    return _Header(
        entry_count=entry_count,
        table_offset=int(h["table_offset"]),
        content_id=str(h["content_id"]),
        declared_size=declared,
    )


def _read_entries(f: BinaryIO, header: _Header, file_size: int, size_known: bool) -> dict[int, _Entry]:
    table = _read_at(f, header.table_offset, header.entry_count * ENTRY.size, file_size, "bảng entry", size_known)
    entries: dict[int, _Entry] = {}
    for i in range(header.entry_count):
        eid, _name_off, flags1, _flags2, offset, size, _pad = ENTRY.unpack_from(table, i * ENTRY.size)
        entries.setdefault(eid, _Entry(id=eid, flags1=flags1, offset=offset, size=size))
    return entries


def _read_icon(f: BinaryIO, entry: _Entry | None, file_size: int, size_known: bool) -> bytes | None:
    """ICON0.PNG is optional: absent, encrypted, oversized or not a PNG → None (never an error)."""
    if entry is None or entry.encrypted or entry.size == 0 or entry.size > MAX_ICON_SIZE:
        return None
    try:
        data = _read_at(f, entry.offset, entry.size, file_size, "ICON0.PNG", size_known)
    except PkgParseError:
        return None
    return data if data.startswith(PNG_SIGNATURE) else None


def _read_at(f: BinaryIO, offset: int, size: int, file_size: int, what: str, size_known: bool) -> bytes:
    """Read an exact region. Out of bounds means "still copying" only when the header did not tell
    us the full size; if the file already has its declared size, the pkg itself is corrupt."""
    if offset + size > file_size:
        if size_known:
            raise PkgParseError(f"{what} trỏ ra ngoài file ({offset + size:,} > {file_size:,} byte) — gói bị hỏng")
        raise PkgIncompleteError(f"{what} nằm ngoài file ({offset + size:,} > {file_size:,} byte) — file thiếu dữ liệu")
    f.seek(offset)
    data = f.read(size)
    if len(data) != size:
        raise PkgIncompleteError(f"Đọc {what} bị thiếu dữ liệu")
    return data


def _build_info(header: _Header, sfo: dict[str, str | int], icon_png: bytes | None, file_size: int) -> PkgInfo:
    def text(key: str) -> str | None:
        value = sfo.get(key)
        if not isinstance(value, str):
            return None
        return _clean(value) or None

    content_id = _clean(header.content_id) or text("CONTENT_ID") or ""
    title_id = text("TITLE_ID") or _title_id_from_content_id(content_id)
    if not title_id:
        raise PkgParseError("Không xác định được Title ID (thiếu TITLE_ID và CONTENT_ID)")
    category = text("CATEGORY")
    system_ver = sfo.get("SYSTEM_VER")

    return PkgInfo(
        content_id=content_id,
        title_id=title_id,
        title=text("TITLE") or title_id,
        app_ver=text("APP_VER"),
        version=text("VERSION"),
        category=category,
        pkg_kind=PkgKind.from_category(category),
        system_ver=system_ver if isinstance(system_ver, int) else None,
        file_size=file_size,
        declared_size=header.declared_size,
        icon_png=icon_png,
    )


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")


def _clean(value: str) -> str:
    """Metadata comes from an untrusted file: control chars (CR/LF...) would forge log lines."""
    return _CONTROL_CHARS.sub(" ", value).strip()


def _title_id_from_content_id(content_id: str) -> str | None:
    """"UP0000-CUSA00000_00-XXXX..." → "CUSA00000"."""
    if len(content_id) >= 16 and content_id[6] == "-":
        candidate = content_id[7:16]
        if candidate[:4].isalpha() and candidate[4:].isdigit():
            return candidate
    return None

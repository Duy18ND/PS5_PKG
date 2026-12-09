"""Draws packaging/ps5hub.ico (blue rounded square + white download arrow) with the standard library only.

    .venv\\Scripts\\python packaging\\make_icon.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent / "ps5hub.ico"
SIZES = (256, 64, 48, 32, 16)
SS = 4  # supersampling per axis


def _inside_rounded(x: float, y: float, r: float) -> bool:
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def _arrow(x: float, y: float) -> bool:
    shaft = 0.43 <= x <= 0.57 and 0.20 <= y <= 0.55
    head = 0.45 <= y <= 0.72 and abs(x - 0.5) <= (0.72 - y) * 1.05
    tray = 0.78 <= y <= 0.86 and 0.24 <= x <= 0.76
    return shaft or head or tray


def _pixel(size: int, px: int, py: int) -> tuple[int, int, int, int]:
    acc = [0.0, 0.0, 0.0, 0.0]
    for sy in range(SS):
        for sx in range(SS):
            x = (px + (sx + 0.5) / SS) / size
            y = (py + (sy + 0.5) / SS) / size
            if not _inside_rounded(x, y, 0.22):
                continue
            if _arrow(x, y):
                rgb = (255, 255, 255)
            else:  # vertical gradient #3b82f6 → #1e3a8a
                t = y
                rgb = (round(59 + (30 - 59) * t), round(130 + (58 - 130) * t), round(246 + (138 - 246) * t))
            acc[0] += rgb[0]
            acc[1] += rgb[1]
            acc[2] += rgb[2]
            acc[3] += 255
    n = SS * SS
    a = acc[3] / n
    if a == 0:
        return (0, 0, 0, 0)
    cov = acc[3] / 255
    return (round(acc[0] / cov), round(acc[1] / cov), round(acc[2] / cov), round(a))


def png(size: int) -> bytes:
    rows = bytearray()
    for py in range(size):
        rows.append(0)
        for px in range(size):
            rows.extend(_pixel(size, px, py))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")


def main() -> None:
    images = [png(s) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for size, data in zip(SIZES, images):
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    OUT.write_bytes(header + entries + b"".join(images))
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()

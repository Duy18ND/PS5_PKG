"""In metadata của file .pkg PS4 dưới dạng JSON (chỉ đọc, không sửa file).

Cách dùng:
    .venv\\Scripts\\python tools\\inspect_pkg.py D:\\pkgs\\game.pkg
    .venv\\Scripts\\python tools\\inspect_pkg.py D:\\pkgs              # mọi *.pkg trong thư mục
    .venv\\Scripts\\python tools\\inspect_pkg.py game.pkg --icon-out icons   # lưu ICON0.PNG
    .venv\\Scripts\\python tools\\inspect_pkg.py game.pkg --sha256           # tính hash (chậm với file lớn)
    .venv\\Scripts\\python tools\\inspect_pkg.py game.pkg --raw              # header + bảng entry + toàn bộ PARAM.SFO

Mã thoát: 0 = tất cả đọc được, 1 = có file lỗi.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ps5hub.pkg import PkgIncompleteError, PkgParseError, debug_dump, parse_pkg, sha256_file  # noqa: E402


def inspect(path: Path, icon_out: Path | None, with_sha: bool, raw: bool) -> tuple[dict[str, object], bool]:
    result: dict[str, object] = {"path": str(path)}
    try:
        info = parse_pkg(path)
    except PkgIncompleteError as exc:
        result.update(ok=False, incomplete=True, error=str(exc))
        ok = False
    except PkgParseError as exc:
        result.update(ok=False, incomplete=False, error=str(exc))
        ok = False
    else:
        ok = True
        result.update(
            ok=True,
            content_id=info.content_id,
            title_id=info.title_id,
            title=info.title,
            pkg_kind=info.pkg_kind.value,
            category=info.category,
            app_ver=info.app_ver,
            version=info.version,
            system_ver=f"0x{info.system_ver:08X}" if info.system_ver is not None else None,
            file_size=info.file_size,
            declared_size=info.declared_size,
            size_matches_header=info.declared_size == info.file_size,
            icon_bytes=len(info.icon_png) if info.icon_png else 0,
        )
        if icon_out and info.icon_png:
            icon_out.mkdir(parents=True, exist_ok=True)
            icon_path = icon_out / f"{info.content_id or info.title_id}.png"
            icon_path.write_bytes(info.icon_png)
            result["icon_saved"] = str(icon_path)
    if with_sha and path.is_file():
        result["sha256"] = sha256_file(path)
    if raw:
        try:
            result["raw"] = debug_dump(path)
        except (PkgParseError, OSError) as exc:
            result["raw"] = f"error: {exc}"
    return result, ok


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Đọc metadata file .pkg PS4")
    parser.add_argument("paths", nargs="+", type=Path, help="file .pkg hoặc thư mục")
    parser.add_argument("--icon-out", type=Path, help="thư mục lưu ICON0.PNG")
    parser.add_argument("--sha256", action="store_true", help="tính SHA-256 (đọc toàn bộ file)")
    parser.add_argument("--raw", action="store_true", help="in header, bảng entry, PARAM.SFO đầy đủ")
    args = parser.parse_args()

    files: list[Path] = []
    for p in args.paths:
        files.extend(sorted(p.glob("*.pkg")) if p.is_dir() else [p])
    if not files:
        print("Không tìm thấy file .pkg nào.", file=sys.stderr)
        return 1

    results = []
    all_ok = True
    for f in files:
        res, ok = inspect(f, args.icon_out, args.sha256, args.raw)
        results.append(res)
        all_ok &= ok
    print(json.dumps(results[0] if len(results) == 1 else results, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

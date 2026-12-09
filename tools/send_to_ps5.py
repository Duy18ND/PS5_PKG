"""Chuột phải file .pkg → Send to → PS5 PKG Hub: đưa file vào thư mục inbox của tool.

Cùng ổ đĩa với inbox → tạo hard link (tức thì, không tốn thêm dung lượng); khác ổ → copy.
Ghi vào `<tên>.pkg.<pid>.part` rồi mới đổi tên, nên watcher không đọc file đang chép dở
(và 2 lần Send To cùng lúc không đụng file tạm của nhau).
Không bao giờ ghi đè: trùng tên khác nội dung → thêm hậu tố " (2)", " (3)"...
Khác ổ → kiểm tra chỗ trống trước khi copy (chừa 512 MiB).

Chạy bằng pythonw (không cửa sổ đen): kết quả hiện bằng hộp thoại Windows.
    pythonw tools\\send_to_ps5.py <file.pkg> [...]   [--copy] [--config đường_dẫn] [--quiet]
Mã thoát: 0 = tất cả OK, 1 = có file lỗi, 2 = lỗi cấu hình.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ps5hub.config import ConfigError, load_config  # noqa: E402
from ps5hub.watcher.inbox import IGNORED_PREFIXES  # noqa: E402

DISK_MARGIN = 512 * 1024 * 1024
SAMPLE = 1024 * 1024  # bytes compared at the start and the end of two same-size files


def same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def same_content(a: Path, b: Path) -> bool:
    """Same size and same first/last 1 MiB (pkg header + tail): the same .pkg, without reading 50 GB."""
    try:
        size = a.stat().st_size
        if size != b.stat().st_size:
            return False
        with a.open("rb") as fa, b.open("rb") as fb:  # NOSONAR - paths are the local user's own CLI args (Send To)
            if fa.read(SAMPLE) != fb.read(SAMPLE):
                return False
            if size > SAMPLE:
                tail = max(0, size - SAMPLE)
                fa.seek(tail)
                fb.seek(tail)
                return fa.read(SAMPLE) == fb.read(SAMPLE)
            return True
    except OSError:
        return False


def inbox_name(name: str) -> str:
    """Drop prefixes the watcher ignores (".x.pkg", "~$x.pkg"), or the file would never show up."""
    while name.startswith(IGNORED_PREFIXES):
        name = name[2:] if name.startswith("~$") else name[1:]
    return name if name.lower().endswith(".pkg") and len(name) > 4 else "game.pkg"


def _free_target(inbox: Path, name: str, src: Path) -> Path | None:
    """Return a free target path in inbox, or None if `src` is already there (same file/same content)."""
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate = inbox / name
    n = 2
    while candidate.exists():
        if same_file(candidate, src) or same_content(candidate, src):
            return None
        candidate = inbox / f"{stem} ({n}){suffix}"
        n += 1
    return candidate


def _check_free_space(inbox: Path, size: int) -> None:
    free = shutil.disk_usage(inbox).free
    if size + DISK_MARGIN > free:
        raise ValueError(
            f"ổ chứa inbox không đủ chỗ: cần {size / 2**30:.1f} GB (+0.5 GB dự phòng), còn trống {free / 2**30:.1f} GB"
        )


def send_file(src: Path, inbox: Path, force_copy: bool = False) -> str:
    """Put one .pkg into the inbox. Returns a human-readable result; raises ValueError/OSError on failure."""
    src = Path(src)
    if not src.is_file():
        raise ValueError(f"{src.name}: không phải file")
    if src.suffix.lower() != ".pkg":
        raise ValueError(f"{src.name}: chỉ nhận file .pkg")
    inbox.mkdir(parents=True, exist_ok=True)
    if src.resolve().parent == inbox.resolve():
        return f"{src.name}: đã nằm trong inbox"

    name = inbox_name(src.name)
    target = _free_target(inbox, name, src)
    if target is None:
        return f"{src.name}: đã có trong inbox, bỏ qua"
    part = inbox / f"{name}.{os.getpid()}.part"  # private to this process: never another copy's file
    part.unlink(missing_ok=True)

    method = "copy"
    if not force_copy:
        try:
            os.link(src, part)  # NOSONAR - src is the local user's own file; part stays inside inbox
            method = "link"
        except OSError:
            pass  # different drive / filesystem without hard links → copy
    try:
        if method == "copy":
            _check_free_space(inbox, src.stat().st_size)
            shutil.copyfile(src, part)
        for _ in range(100):
            try:
                os.rename(part, target)  # Windows: fails instead of overwriting
                break
            except FileExistsError:  # another Send To took this name meanwhile
                target = _free_target(inbox, name, src)
                if target is None:
                    part.unlink(missing_ok=True)
                    return f"{src.name}: đã có trong inbox, bỏ qua"
        else:
            raise OSError("không tìm được tên trống trong inbox")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    how = "liên kết (không tốn thêm dung lượng)" if method == "link" else "sao chép"
    return f"{src.name} → {target.name} ({how})"


def app_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1.5) as r:
            return r.status == 200
    except OSError:
        return False


def notify(title: str, text: str, error: bool = False) -> None:
    """Message box on Windows (pythonw has no console), stdout elsewhere."""
    if os.name == "nt" and (sys.stdout is None or not sys.stdout.isatty()):
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)
    else:
        print(f"{title}\n{text}", file=sys.stderr if error else sys.stdout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Đưa file .pkg vào inbox của PS5 PKG Hub")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    parser.add_argument("--copy", action="store_true", help="luôn copy, không tạo hard link")
    parser.add_argument("--quiet", action="store_true", help="không hiện hộp thoại khi thành công")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        notify("PS5 PKG Hub", f"Lỗi cấu hình:\n{exc}", error=True)
        return 2

    lines, failed = [], 0
    for f in args.files:
        try:
            lines.append("✓ " + send_file(f, config.paths.inbox_dir, force_copy=args.copy))
        except (ValueError, OSError) as exc:
            failed += 1
            lines.append(f"✗ {f.name}: {exc}")

    if not app_running(config.ui.port):
        lines.append("\nTool chưa chạy — file sẽ được xử lý khi bạn mở run.bat.")
    else:
        lines.append(f"\nXem danh mục: http://127.0.0.1:{config.ui.port}")
    if failed or not args.quiet:
        notify("PS5 PKG Hub — Send to", "\n".join(lines), error=bool(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

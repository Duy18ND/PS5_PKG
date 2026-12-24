"""Move a file to the Windows Recycle Bin (so a mistaken delete can be restored).

SHFileOperationW + FOF_ALLOWUNDO. FOF_WANTNUKEWARNING makes Windows ASK before destroying a file
permanently instead of recycling it (file larger than the Recycle Bin's limit, drive without a
Recycle Bin): the tool never deletes a .pkg for good without the user seeing it.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

FO_DELETE = 0x0003
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400
FOF_WANTNUKEWARNING = 0x4000


class TrashError(Exception):
    """The file is still where it was (or the user said no). Message is shown as-is."""


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_trash(path: Path) -> None:
    """Recycle `path` (a single regular file). Raises TrashError if it is still there afterwards."""
    path = Path(path)
    if os.name != "nt":
        raise TrashError("Chỉ hỗ trợ Thùng rác trên Windows")
    if not path.is_file():
        raise TrashError(f"Không tìm thấy file {path.name}")
    op = _SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = str(path.resolve()) + "\0"  # double-NUL terminated list (ctypes adds the last NUL)
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if op.fAnyOperationsAborted:
        raise TrashError("Đã hủy — file vẫn còn nguyên")
    if rc != 0 or path.exists():
        raise TrashError(
            f"Windows không xóa được {path.name} (mã {rc:#x}) — file đang được mở bởi chương trình khác?"
        )

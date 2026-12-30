"""REST API `/api/*` + `/icons/*` for the web UI.

Runs only on the loopback UI server, behind the Host/Origin guard in `main.create_ui_app`.
Install commands never call DPI here: they go through `InstallQueue` (one worker, one at a time).

Error format: `{"detail": "<thông điệp>", "code": "<mã>"}` with codes
not_found · invalid_state · missing_base · dpi_unavailable · file_missing · bad_name · exists ·
too_large · incomplete · ps5_pkg · not_pkg · busy · outside_inbox · trash_failed.
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any

import anyio
from fastapi import APIRouter, Query, Request
from starlette.requests import ClientDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from ps5hub import __version__
from ps5hub.catalog import PackageNotFound, TitleGroup
from ps5hub.install_queue import MissingBase
from ps5hub.models import BUSY_STATUSES, InvalidTransition, Package, PackageStatus
from ps5hub.pkg.parser import PKG_MAGIC, PS5_PKG_MAGIC
from ps5hub.services import Services
from ps5hub.trash import TrashError, send_to_trash

log = logging.getLogger("ps5hub.api")

router = APIRouter(prefix="/api")
icons_router = APIRouter()

UPLOAD_BUFFER = 8 * 1024 * 1024
DISK_MARGIN = 512 * 1024 * 1024  # keep at least this much free after an upload
DISK_CHECK_EVERY = 128 * 1024 * 1024  # re-check free space while writing (chunked / parallel uploads)

# Bytes still to be written by uploads in progress, so two parallel 40 GB uploads cannot both pass
# the initial free-space check. Only touched from the event loop; the check and the reservation
# happen with no await in between.
_upload_reservations: dict[int, int] = {}
_upload_ids = itertools.count(1)
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status)


def _services(request: Request) -> Services:
    return request.app.state.services


# ---------------------------------------------------------------- serialization


def package_json(pkg: Package) -> dict[str, Any]:
    """Public view of a package. The download token is deliberately not exposed."""
    return {
        "id": pkg.id,
        "file_name": pkg.path.name,
        "path": str(pkg.path),
        "file_exists": pkg.path.is_file(),
        "file_size": pkg.file_size,
        "status": pkg.status.value,
        "pkg_kind": pkg.pkg_kind.value,
        "title": pkg.title,
        "title_id": pkg.title_id,
        "content_id": pkg.content_id,
        "app_ver": pkg.app_ver,
        "version": pkg.version,
        "category": pkg.category,
        "icon_url": f"/icons/{pkg.id}.png" if pkg.icon_path else None,
        "sha256": pkg.sha256,
        "error": pkg.error,
        "created_at": pkg.created_at.isoformat() if pkg.created_at else None,
        "updated_at": pkg.updated_at.isoformat() if pkg.updated_at else None,
    }


def group_json(group: TitleGroup) -> dict[str, Any]:
    return {
        "title_id": group.title_id,
        "title": group.title,
        "has_base": group.has_base,
        "icon_url": next((f"/icons/{p.id}.png" for p in group.packages if p.icon_path), None),
        "total_size": sum(p.file_size for p in group.packages),
        "packages": [package_json(p) for p in group.packages],
    }


def _require(services: Services, package_id: int) -> Package:
    pkg = services.catalog.get(package_id)
    if pkg is None:
        raise ApiError(404, "not_found", f"Không có gói #{package_id}")
    return pkg


def _require_queue(services: Services):
    if services.queue is None:
        raise ApiError(503, "dpi_unavailable", services.unavailable_reason or "Chưa có trình gửi lệnh cài")
    return services.queue


def _queue_call(fn, *args, **kwargs):
    """Run an InstallQueue method and map its exceptions to API errors."""
    try:
        return fn(*args, **kwargs)
    except MissingBase as exc:
        raise ApiError(409, "missing_base", str(exc)) from exc
    except InvalidTransition as exc:
        raise ApiError(409, "invalid_state", str(exc)) from exc
    except PackageNotFound as exc:
        raise ApiError(404, "not_found", str(exc)) from exc


# ---------------------------------------------------------------- info


@router.get("/config")
def get_config(request: Request) -> dict[str, Any]:
    s = _services(request)
    c = s.config
    return {
        "version": __version__,
        "ps5_ip": c.ps5.ip,
        "dpi_mode": c.ps5.dpi_mode,
        "auto_install": c.install.auto_install,
        "inbox_dir": str(c.paths.inbox_dir),
        "pkg_server": f"http://{s.pkg_host}:{c.pkg_server.port}",  # NOSONAR - LAN-only server; PS5 DPI downloads over plain HTTP
        "install_available": s.queue is not None,
        "install_unavailable_reason": s.unavailable_reason,
    }


@router.get("/ps5/status")
def ps5_status(request: Request, refresh: bool = False) -> dict[str, Any]:
    s = _services(request)
    online = s.ping_ps5(refresh=refresh)
    return {
        "ps5_ip": s.config.ps5.ip,
        "dpi_mode": s.config.ps5.dpi_mode,
        "dpi_available": s.dpi is not None,
        "online": online,
        "install_available": s.queue is not None,
        "install_unavailable_reason": s.unavailable_reason,
        # Why the PS5 may fail to DOWNLOAD even though DPI answers (route changed, Windows Firewall/Public).
        "network_warnings": s.network_warnings(refresh=refresh),
        "message": (
            "Chưa có DPI client"
            if online is None
            else ("PS5 sẵn sàng" if online else "Không kết nối được DPI — PS5 tắt hoặc chưa chạy exploit/etaHEN?")
        ),
    }


@router.get("/ps5/library")
def ps5_library(request: Request, refresh: bool = False) -> dict[str, Any]:
    """Games installed on the PS5, read-only over its FTP (cached; never writes to the PS5)."""
    return _services(request).ps5_library(refresh=refresh).to_json()


# ---------------------------------------------------------------- catalog


@router.get("/games")
def list_games(request: Request) -> dict[str, Any]:
    s = _services(request)
    return {
        "titles": [group_json(g) for g in s.catalog.list_grouped()],
        "others": [package_json(p) for p in s.catalog.list_ungrouped()],
        "hidden_count": s.catalog.hidden_count(),
    }


@router.post("/catalog/unhide-all")
def unhide_all(request: Request) -> dict[str, Any]:
    """Show again every package hidden with "Ẩn khỏi danh sách"."""
    s = _services(request)
    ids = s.catalog.unhide_all()
    if ids:
        s.catalog.log(None, "unhide", "ok", f"Hiện lại {len(ids)} gói đã ẩn")
    return {"unhidden": ids}


@router.get("/packages/{package_id}")
def get_package(request: Request, package_id: int) -> dict[str, Any]:
    return package_json(_require(_services(request), package_id))


@router.delete("/packages/{package_id}")
def delete_package(request: Request, package_id: int) -> dict[str, Any]:
    """Hide from the lists ("Ẩn khỏi danh sách"). The .pkg file stays on disk and the row is kept, so the
    watcher does not re-add it at the next start; it shows again if the file changes (or "Hiện lại")."""
    s = _services(request)
    pkg = _require(s, package_id)
    if pkg.status in BUSY_STATUSES:
        raise ApiError(409, "invalid_state", "Gói đang trong hàng đợi cài — hủy khỏi hàng đợi trước")
    if pkg.path.is_file():
        s.catalog.hide(package_id)
        log_id = package_id
    else:  # nothing left on disk to keep out of sight
        s.catalog.delete(package_id)
        log_id = None
    s.catalog.log(log_id, "hide", "ok", f"#{package_id} {pkg.path.name} (file vẫn giữ nguyên)")
    return {"deleted": package_id, "hidden": True}


# Only packages the PS5 has fully downloaded (DPI v2 answers after the download) may lose their file.
_FILE_DELETABLE = frozenset({PackageStatus.SENT, PackageStatus.INSTALLED_VERIFIED})


@router.post("/packages/{package_id}/delete-file")
def delete_package_file(request: Request, package_id: int) -> dict[str, Any]:
    """Move an installed package's .pkg to the Windows Recycle Bin and drop it from the catalog.

    Never touches the PS5. Refused unless the package was sent (installed), its file is inside the
    inbox folder, and the PS5 is not downloading it right now.
    """
    s = _services(request)
    pkg = _require(s, package_id)
    if pkg.status not in _FILE_DELETABLE:
        raise ApiError(409, "invalid_state", "Chỉ xóa file khi gói đã được cài lên PS5 (trạng thái Đã gửi DPI)")
    if not pkg.path.is_file():
        raise ApiError(409, "file_missing", f"File {pkg.path.name} không còn trên ổ đĩa")
    inbox = os.path.normcase(str(s.config.paths.inbox_dir.resolve()))
    if os.path.normcase(str(pkg.path.resolve().parent)) != inbox:
        raise ApiError(409, "outside_inbox", "Chỉ xóa được file nằm trong thư mục inbox của tool")
    progress = s.downloads.progress(pkg.token) if pkg.token else None
    if progress is not None and progress.active_streams > 0:
        raise ApiError(409, "busy", "PS5 đang tải file này — chờ tải xong rồi thử lại")
    try:
        send_to_trash(pkg.path)
    except TrashError as exc:
        raise ApiError(409, "trash_failed", str(exc)) from exc
    with contextlib.suppress(PackageNotFound):
        s.catalog.delete(package_id)
    s.catalog.log(None, "delete_file", "ok", f"#{package_id} {pkg.path.name} → Thùng rác (game trên PS5 giữ nguyên)")
    log.info("Đã chuyển %s vào Thùng rác", pkg.path)
    return {"deleted": package_id, "file_name": pkg.path.name, "freed_bytes": pkg.file_size}


@router.post("/packages/{package_id}/rescan")
def rescan_package(request: Request, package_id: int) -> dict[str, Any]:
    s = _services(request)
    pkg = _require(s, package_id)
    if pkg.status in BUSY_STATUSES:
        raise ApiError(409, "invalid_state", "Gói đang trong hàng đợi cài")
    try:
        s.ingestor.rescan(package_id)
    except FileNotFoundError as exc:
        raise ApiError(409, "file_missing", str(exc)) from exc
    except InvalidTransition as exc:
        raise ApiError(409, "invalid_state", str(exc)) from exc
    return package_json(s.catalog.require(package_id))


# ---------------------------------------------------------------- install / queue


class InstallRequest(BaseModel):
    confirm_missing_base: bool = False


@router.post("/packages/{package_id}/install")
def install_package(request: Request, package_id: int, body: InstallRequest | None = None) -> dict[str, Any]:
    s = _services(request)
    pkg = _require(s, package_id)
    if pkg.status is PackageStatus.INVALID:
        raise ApiError(409, "invalid_state", f"Gói không hợp lệ, không thể cài: {pkg.error or ''}".strip())
    if pkg.status is PackageStatus.NEW:
        raise ApiError(409, "invalid_state", "Gói chưa được đọc xong thông tin")
    if not pkg.path.is_file():
        raise ApiError(409, "file_missing", f"Không còn file {pkg.path.name}")
    queue = _require_queue(s)
    _queue_call(queue.enqueue, package_id, confirm_missing_base=bool(body and body.confirm_missing_base))
    return package_json(s.catalog.require(package_id))


@router.post("/titles/{title_id}/install")
def install_title(request: Request, title_id: str) -> dict[str, Any]:
    s = _services(request)
    if not s.catalog.list_title(title_id):
        raise ApiError(404, "not_found", f"Không có game {title_id}")
    queue = _require_queue(s)
    _queue_call(queue.enqueue_title, title_id)
    return {"title_id": title_id, "packages": [package_json(p) for p in s.catalog.list_title(title_id)]}


@router.post("/packages/{package_id}/cancel")
def cancel_package(request: Request, package_id: int) -> dict[str, Any]:
    s = _services(request)
    _require(s, package_id)
    _queue_call(_require_queue(s).cancel, package_id)
    return package_json(s.catalog.require(package_id))


def _snapshot_json(s: Services) -> dict[str, Any]:
    if s.queue is None:
        return {
            "available": False,
            "reason": s.unavailable_reason,
            "running": False,
            "paused": False,
            "pause_reason": None,
            "current": None,
            "download": None,
            "pending": [],
        }
    snap = s.queue.snapshot()
    current = s.catalog.get(snap.current_package_id) if snap.current_package_id is not None else None
    pending = [p for p in (s.catalog.get(i) for i in snap.pending_package_ids) if p is not None]
    return {
        "available": True,
        "reason": None,
        "running": snap.running,
        "paused": snap.paused,
        "pause_reason": snap.pause_reason,
        "current": package_json(current) if current else None,
        "download": _download_json(s, current) if current else None,
        "pending": [package_json(p) for p in pending],
    }


def _download_json(s: Services, pkg: Package) -> dict[str, Any] | None:
    """How much of the package being sent the PS5 has fetched (DPI v2 answers only after the download)."""
    progress = s.downloads.progress(pkg.token)
    if progress is None:
        return None
    return {
        "size": progress.size,
        "covered": progress.covered,
        "percent": round(progress.fraction * 100, 1),
        "active_streams": progress.active_streams,
        "idle_seconds": round(progress.idle_seconds, 1),
    }


@router.get("/queue")
def get_queue(request: Request) -> dict[str, Any]:
    return _snapshot_json(_services(request))


@router.post("/queue/pause")
def pause_queue(request: Request) -> dict[str, Any]:
    s = _services(request)
    _require_queue(s).pause("Tạm dừng bởi người dùng")
    return _snapshot_json(s)


@router.post("/queue/resume")
def resume_queue(request: Request) -> dict[str, Any]:
    s = _services(request)
    _require_queue(s).resume()
    return _snapshot_json(s)


# ---------------------------------------------------------------- logs


@router.get("/logs")
def get_logs(request: Request, limit: int = Query(200, ge=1, le=5000)) -> list[dict[str, Any]]:
    return [
        {
            "id": e.id,
            "package_id": e.package_id,
            "action": e.action,
            "result": e.result,
            "message": e.message,
            "at": e.at.isoformat(),
        }
        for e in _services(request).catalog.list_logs(limit)
    ]


# ---------------------------------------------------------------- upload


def safe_upload_name(name: str) -> str:
    """Validate a client-supplied file name: plain base name, `.pkg`, no Windows-illegal chars."""
    name = (name or "").strip().rstrip(". ")
    base = Path(name.replace("\\", "/")).name
    if not base or base != name or _BAD_NAME_CHARS.search(base) or len(base) > 200:
        raise ApiError(400, "bad_name", "Tên file không hợp lệ")
    if not base.lower().endswith(".pkg") or base.startswith((".", "~$")):
        raise ApiError(400, "bad_name", "Chỉ nhận file .pkg")
    if base.split(".")[0].lower() in _RESERVED:
        raise ApiError(400, "bad_name", "Tên file trùng tên thiết bị của Windows")
    return base


async def _stream_until_disconnect(request: Request):
    """request.stream() that ends quietly (sets request.state.upload_disconnected) when the client
    goes away — a cancelled browser upload is normal, not an "Exception in ASGI application"."""
    request.state.upload_disconnected = False
    try:
        async for chunk in request.stream():
            yield chunk
    except ClientDisconnect:
        request.state.upload_disconnected = True


def _check_magic(head: bytes, name: str) -> None:
    """Refuse a non-PS4 pkg from its first bytes, before a multi-GB upload fills the disk for nothing."""
    if head[:4] == PKG_MAGIC:
        return
    if head[:4] == PS5_PKG_MAGIC:
        raise ApiError(
            415, "ps5_pkg", f"{name} là PKG định dạng PS5 (\\x7fFIH) — tool chỉ cài được PKG PS4 (fPKG CUSA…, \\x7fCNT)"
        )
    raise ApiError(415, "not_pkg", f"{name} không phải file PKG PS4 (sai magic \\x7fCNT)")


def _write_all(f, data: bytes) -> None:
    view = memoryview(data)
    while view:
        n = f.write(view)
        view = view[n:]


def _close_upload(f, part_to_delete: Path | None) -> None:
    f.close()
    if part_to_delete is not None:
        with contextlib.suppress(OSError):
            part_to_delete.unlink()


@router.post("/upload")
async def upload(request: Request, name: str = Query(..., description="tên file .pkg")) -> dict[str, Any]:
    """Raw-body upload (`fetch(url, {method: "POST", body: file})`) streamed into the inbox.

    Written to `<name>.part` (ignored by the watcher), then renamed to `<name>` when complete;
    the watcher picks it up from there like any other file.
    """
    s = _services(request)
    inbox = s.config.paths.inbox_dir
    base = safe_upload_name(name)
    target = inbox / base
    part = inbox / (base + ".part")

    length_header = request.headers.get("content-length")
    expected = int(length_header) if length_header and length_header.isdigit() else None
    inbox.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise ApiError(409, "exists", f"Đã có file {base} trong inbox")
    free = await anyio.to_thread.run_sync(lambda: shutil.disk_usage(inbox).free)
    # ---- no await from here until the reservation is recorded ----
    reserved = sum(_upload_reservations.values())
    if (expected or 0) + reserved + DISK_MARGIN > free:
        need = f"cần {expected:,} byte, " if expected is not None else ""
        busy = f" (các file đang tải lên khác cần thêm {reserved:,})" if reserved else ""
        raise ApiError(507, "too_large", f"Ổ đĩa không đủ chỗ: {need}còn trống {free:,}{busy}")
    upload_id = next(_upload_ids)
    _upload_reservations[upload_id] = expected or 0
    try:
        # Shielded so a cancellation cannot drop the file object the thread just opened; it is then
        # delivered at the next await, inside the try/finally below that closes and deletes it.
        with anyio.CancelScope(shield=True):
            f = await anyio.to_thread.run_sync(lambda: part.open("xb", buffering=0))
    except BaseException as exc:
        _upload_reservations.pop(upload_id, None)
        if isinstance(exc, FileExistsError):
            raise ApiError(409, "exists", f"{base} đang được tải lên") from exc
        raise

    written = 0
    next_check = DISK_CHECK_EVERY
    ok = False
    disconnected = False
    magic_checked = False
    try:
        head = bytearray()
        chunks: list[bytes] = []
        buffered = 0
        async for chunk in _stream_until_disconnect(request):
            if not chunk:
                continue
            if not magic_checked:
                head += chunk[: len(PKG_MAGIC) - len(head)]
                if len(head) >= len(PKG_MAGIC):
                    _check_magic(bytes(head), base)
                    magic_checked = True
            chunks.append(chunk)
            buffered += len(chunk)
            if buffered >= UPLOAD_BUFFER:
                data = b"".join(chunks)
                chunks.clear()
                buffered = 0
                await anyio.to_thread.run_sync(_write_all, f, data)
                written += len(data)
                if expected is not None:
                    _upload_reservations[upload_id] = max(0, expected - written)
                if written >= next_check:
                    next_check += DISK_CHECK_EVERY
                    free = await anyio.to_thread.run_sync(lambda: shutil.disk_usage(inbox).free)
                    if free < DISK_MARGIN:
                        raise ApiError(507, "disk_full", f"Ổ đĩa sắp đầy (còn {free:,} byte) — đã dừng tải lên {base}")
        disconnected = request.state.upload_disconnected
        if not magic_checked and not disconnected:
            _check_magic(bytes(head), base)  # file shorter than the magic
        if chunks and not disconnected:
            data = b"".join(chunks)
            await anyio.to_thread.run_sync(_write_all, f, data)
            written += len(data)
        ok = not disconnected and (expected is None or written == expected)
    finally:
        _upload_reservations.pop(upload_id, None)
        # Shielded: if the request task is being cancelled (tab closed, server stopping), an unshielded
        # await here would be cancelled too, leaving a huge .part that blocks every retry with 409.
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(_close_upload, f, None if ok else part)
    if disconnected:
        log.info("Tải lên %s bị hủy giữa chừng (%s byte) — đã xóa file tạm", base, f"{written:,}")
        raise ApiError(400, "aborted", f"Tải lên {base} bị ngắt giữa chừng")
    if not ok:
        raise ApiError(400, "incomplete", f"Tải lên bị thiếu dữ liệu: {written:,}/{expected:,} byte")
    try:
        os.rename(part, target)  # fails (no overwrite) if the target appeared meanwhile
    except FileExistsError as exc:
        part.unlink(missing_ok=True)
        raise ApiError(409, "exists", f"Đã có file {base} trong inbox") from exc
    s.catalog.log(None, "upload", "ok", f"{base} ({written:,} byte)")
    log.info("Đã nhận file tải lên: %s (%s byte)", base, f"{written:,}")
    # File was just written and atomically renamed by us: ingest immediately instead of making the UI
    # wait stable_seconds (5 s) for the inbox watcher.
    try:
        await anyio.to_thread.run_sync(s.ingestor.handle_ready, target)
    except Exception:
        log.exception("Lỗi khi đọc ngay file vừa tải lên %s", base)
    return {"file_name": base, "size": written}


# ---------------------------------------------------------------- icons


@icons_router.get("/icons/{package_id:int}.png")
def get_icon(request: Request, package_id: int) -> FileResponse:
    path = _services(request).catalog.icon_file(package_id)
    if not path.is_file():
        raise ApiError(404, "not_found", "Không có icon")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})

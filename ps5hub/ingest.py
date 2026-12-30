"""What happens to a file once the watcher says it is ready (or gone).

    ready file ─► Catalog.register_file ─► parse_pkg ─┬─► PARSED  (─► queue if auto_install)
                                                      ├─► NEW + error   (still copying: retried when it changes)
                                                      └─► INVALID + error (not a PS4 pkg / corrupt / duplicate)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from ps5hub.catalog import Catalog, DuplicatePackage
from ps5hub.models import BUSY_STATUSES, PackageStatus
from ps5hub.pkg import PkgIncompleteError, PkgParseError, parse_pkg

log = logging.getLogger("ps5hub.ingest")

# Kept in the catalog when their file disappears: it is history (or the queue owns it).
_KEEP_WHEN_REMOVED = BUSY_STATUSES | {PackageStatus.SENT, PackageStatus.INSTALLED_VERIFIED}
REMOVED_ERROR = "File đã bị xóa/di chuyển khỏi inbox"


class Ingestor:
    def __init__(self, catalog: Catalog, queue=None, auto_install: bool = False) -> None:
        self.catalog = catalog
        self.queue = queue  # InstallQueue | None (None until T4 / when DPI is unavailable)
        self.auto_install = auto_install

    def handle_ready(self, path: Path) -> None:
        path = Path(path)
        try:
            st = path.stat()
        except OSError:
            return  # vanished between scan and now
        reg = self.catalog.register_file(path, st.st_size, st.st_mtime_ns)
        pkg = reg.package
        if not reg.needs_parse:
            if pkg.status in BUSY_STATUSES and (pkg.file_size, pkg.file_mtime_ns) != (st.st_size, st.st_mtime_ns):
                log.warning("%s thay đổi trong khi đang ở hàng đợi cài — bỏ qua thay đổi", path.name)
            return

        try:
            info = parse_pkg(path)
        except PkgIncompleteError as exc:
            # The watcher only reports files that are stable AND no longer open, so this is usually a
            # copy/download cut short. Stay NEW (not INVALID): package_size at 0x430 is still CẦN XÁC MINH,
            # and NEW is never servable. A complete copy (file changes) or "Đọc lại" parses it again.
            self.catalog.set_error(
                pkg.id, f"File chưa đủ dữ liệu (chép/tải bị đứt?) — chép lại file đầy đủ hoặc bấm Đọc lại. {exc}"
            )
            log.info("%s: %s", path.name, exc)
            return
        except PkgParseError as exc:
            self.catalog.set_status(pkg.id, PackageStatus.INVALID, str(exc))
            self.catalog.log(pkg.id, "parse", "invalid", f"{path.name}: {exc}")
            log.warning("%s không hợp lệ: %s", path.name, exc)
            return

        try:
            pkg = self.catalog.set_parsed(pkg.id, info)
        except DuplicatePackage as exc:
            other = self.catalog.get(exc.existing_id)
            where = f" ({other.path.name})" if other else ""
            msg = f"Trùng với gói #{exc.existing_id}{where}: cùng {info.content_id or info.title_id} v{info.app_ver}"
            self.catalog.set_status(pkg.id, PackageStatus.INVALID, msg)
            self.catalog.log(pkg.id, "parse", "duplicate", msg)
            log.warning("%s: %s", path.name, msg)
            return

        self.catalog.log(pkg.id, "parse", "ok", f"{path.name}: {info.title} [{info.title_id}] {info.pkg_kind} v{info.app_ver}")
        log.info("Đã thêm: %s [%s] %s v%s", info.title, info.title_id, info.pkg_kind, info.app_ver)

        if self.auto_install and self.queue is not None:
            try:
                self.queue.enqueue(pkg.id)
                self.catalog.log(pkg.id, "auto_install", "queued")
            except Exception as exc:  # MissingBase etc.: leave PARSED, user decides in the UI
                self.catalog.log(pkg.id, "auto_install", "skipped", str(exc))
                log.info("Không tự cài %s: %s", path.name, exc)

    def handle_removed(self, path: Path) -> None:
        pkg = self.catalog.get_by_path(Path(path))
        if pkg is None:
            return
        # A hidden row is dropped with its file: kept, it would also hide a later copy of the same file.
        if pkg.status in _KEEP_WHEN_REMOVED and not pkg.hidden:
            if pkg.error == REMOVED_ERROR:
                return
            self.catalog.set_error(pkg.id, REMOVED_ERROR)
            self.catalog.log(pkg.id, "file", "removed", f"{Path(path).name} (giữ lại lịch sử)")
            return
        self.catalog.delete(pkg.id)
        self.catalog.log(None, "file", "removed", f"{Path(path).name} (#{pkg.id} đã xóa khỏi danh mục)")

    def reconcile_inbox(self, inbox_dir: Path) -> None:
        """Sync catalog rows with `inbox_dir` at startup (portable folder moved/copied, or files deleted while closed)."""
        inbox_resolved = Path(inbox_dir).resolve()
        inbox_key = os.path.normcase(str(inbox_resolved))
        for pkg in self.catalog.list_all():
            in_inbox = os.path.normcase(str(pkg.path.resolve().parent)) == inbox_key
            if in_inbox and pkg.path.is_file():
                continue
            candidate = Path(inbox_dir) / pkg.path.name
            if candidate.is_file() and self.catalog.relocate(pkg.id, candidate, clear_error_if=REMOVED_ERROR) is not None:
                log.info("Đã cập nhật đường dẫn gói #%d → %s", pkg.id, candidate)
                continue
            self.handle_removed(pkg.path)

    def rescan(self, package_id: int) -> None:
        """User asked to re-read a package (e.g. after fixing an INVALID file)."""
        pkg = self.catalog.require(package_id)
        if not pkg.path.is_file():
            raise FileNotFoundError(f"Không còn file {pkg.path.name} trong inbox")
        if pkg.status is not PackageStatus.NEW:
            self.catalog.set_status(pkg.id, PackageStatus.NEW)
        self.handle_ready(pkg.path)

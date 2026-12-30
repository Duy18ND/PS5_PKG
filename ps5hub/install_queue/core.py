"""Install queue — the ONLY place that sends install commands to the PS5.

- Exactly one worker thread → at most one package in SENDING, ever.
- Before each job: dpi.ping(); offline → the job goes back to the front and the queue pauses
  ("PS5 chưa sẵn sàng"). The user resumes when the PS5 is ready.
- Order: FIFO across games; within one title_id the pending package with the lowest
  install order (base → update by app_ver → dlc) goes first.
- Update/DLC whose base is not in the catalog, or is there but not sent/queued yet → MissingBase unless
  the user confirms (otherwise a lone "Cài" on a DLC would reach the PS5 before its base).
- A failed package with packages of the SAME title still pending → the queue pauses (no update/DLC is
  sent after its base failed).
- `preflight()` (route to the PS5 still goes through the pkg server's IP) is checked before each command:
  a problem → nothing is sent, the job goes back to the front and the queue pauses.
- At least `min_gap_seconds` between two submits.
- Retry: at most 1 automatic retry, and ONLY if the command certainly did not reach the PS5
  (connection refused before sending). A timeout after sending is never retried: the PS5 may be
  installing already and a second command could install twice.
- Losing the PS5 mid-queue, or DPI not configured → the package FAILS and the queue pauses, so the
  remaining packages are not burned through.
- After an app restart: SENDING → FAILED (unknown outcome); QUEUED → reloaded, queue starts PAUSED
  so nothing is sent until the user presses resume.
- Big packages (DPI v2 answers only after the PS5 downloaded the whole file): while the pkg server sees
  the PS5 fetching THIS package, the queue keeps waiting for DPI's real answer instead of failing at
  dpi_timeout. The package stays SENDING and the next one is not sent until this download ends — still
  one command at a time. No byte for DOWNLOAD_STALL_SECONDS → fail + pause as before.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ps5hub.catalog.store import Catalog, PackageNotFound, install_sort_key
from ps5hub.dpi.base import DpiClient, DpiNotConfigured, DpiProtocolError, DpiUnavailable
from ps5hub.server.downloads import DownloadTracker
from ps5hub.models import InvalidTransition, Package, PackageStatus, PkgKind, can_transition

log = logging.getLogger("ps5hub.queue")

S = PackageStatus
OFFLINE_REASON = "PS5 chưa sẵn sàng — bật PS5, chạy exploit/etaHEN rồi bấm Tiếp tục"
# No byte served to the PS5 for this long while DPI is still silent → the download is considered stuck.
DOWNLOAD_STALL_SECONDS = 120.0
# DPI timed out / refused and the pkg server never saw the PS5 ask for the file (seen on PS5 10.40: Windows
# reset the cable's network to Public → Firewall dropped port 8800, PS5 logged 0x80431068).
NO_DOWNLOAD_HINT = (
    "PS5 chưa tải byte nào từ PC — thường do Windows Firewall chặn cổng tải file (Windows tự đổi mạng dây LAN "
    "sang Public) hoặc dây LAN/IP sai: xem cảnh báo mạng trên app, làm lại Bước 4 (Phần A) trong Hướng dẫn"
)
NO_DOWNLOAD_PAUSE = "PS5 không tải được file từ PC — xử lý Firewall/mạng (xem gói bị lỗi) rồi bấm Tiếp tục"
# DPI refused after the PS5 DID fetch part of the file (seen 2026-12-23 on PS5 10.40: header read 64 KB × 8,
# ~90 s later {"res":"-1","error":"install failed"}) → network/PC are fine; PS5 logs showed the BGFT task was
# created but never started (queued behind/blocked on the PS5 side, see docs/PS5_ENV.md "Lần cài thử 4").
PS5_REJECTED_HINT = (
    "PS5 đã đọc được {done} của file nên mạng/PC không lỗi — PS5 đã nhận gói nhưng chưa tải: mở Downloads/Uploads "
    "trên PS5, nếu gói nằm 'Đang chờ' thì hủy mục tải khác đang kẹt (bản cập nhật/game cũ không chạy) hoặc chọn gói "
    "→ bắt đầu tải; xem thêm thông báo/mã lỗi và dung lượng SSD rồi bấm Thử lại. Vẫn lỗi: gói có thể không phải "
    "fPKG hoặc bị hỏng"
)
SAME_TITLE_PAUSE = "Gói #{id} lỗi — tạm dừng để không gửi Update/DLC của game này trước Base. Xử lý rồi bấm Tiếp tục"
# A base in one of these states will be installed before (or was installed before) a new update/DLC.
_BASE_READY = (S.SENT, S.INSTALLED_VERIFIED, S.QUEUED, S.SENDING)


class MissingBase(Exception):
    """enqueue() of an update/DLC whose title has no base package in the catalog.

    The API answers 409 and the UI asks the user; re-calling with confirm_missing_base=True queues it.
    """

    def __init__(self, package_id: int, title_id: str | None, base_in_catalog: bool = False) -> None:
        if base_in_catalog:
            message = (
                f"Gói #{package_id} ({title_id}) là Update/DLC nhưng bản Base của game này chưa được gửi cài — "
                "cài Base trước (hoặc bấm 'Cài tất cả (đúng thứ tự)'). Chỉ chọn 'Vẫn cài' nếu Base đã có sẵn trên PS5"
            )
        else:
            message = f"Gói #{package_id} ({title_id}) là Update/DLC nhưng chưa có bản Base trong danh mục"
        super().__init__(message)
        self.package_id = package_id
        self.title_id = title_id
        self.base_in_catalog = base_in_catalog


@dataclass(frozen=True)
class QueueSnapshot:
    running: bool
    paused: bool
    pause_reason: str | None
    current_package_id: int | None
    pending_package_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class _Job:
    package_id: int
    title_id: str | None
    sort_key: tuple[int, str, int]


class InstallQueue:
    def __init__(
        self,
        catalog: Catalog,
        dpi: DpiClient,
        url_for_token: Callable[[str], str],
        min_gap_seconds: float,
        retry_delay_seconds: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
        downloads: DownloadTracker | None = None,
        preflight: Callable[[], str | None] | None = None,
    ) -> None:
        self.catalog = catalog
        self.downloads = downloads
        self.preflight = preflight
        self.dpi = dpi
        self.url_for_token = url_for_token
        self.min_gap_seconds = min_gap_seconds
        self.retry_delay_seconds = retry_delay_seconds
        self._clock = clock
        self._cond = threading.Condition()
        self._pending: list[_Job] = []
        self._current: int | None = None
        self._paused = False
        self._pause_reason: str | None = None
        self._stopping = False
        self._last_submit: float | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self._thread is not None:
            return
        self._recover()
        self._stopping = False
        self._thread = threading.Thread(target=self._run, name="install-queue", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=self.dpi.timeout + 5)
            self._thread = None

    def _recover(self) -> None:
        """Reload state left in the catalog by a previous run (the queue itself lives in RAM)."""
        reloaded = 0
        with self._cond:
            known = {j.package_id for j in self._pending}
            for pkg in self.catalog.list_all():
                if pkg.status is S.SENDING:
                    self.catalog.set_status(
                        pkg.id, S.FAILED, "App bị tắt khi đang gửi lệnh — kiểm tra trên PS5 trước khi cài lại"
                    )
                    self.catalog.log(pkg.id, "recover", "failed", "SENDING lúc tắt app → FAILED")
                elif pkg.status is S.QUEUED and pkg.id not in known:
                    self._pending.append(_job_for(pkg))
                    reloaded += 1
            if reloaded:
                self._paused = True
                self._pause_reason = f"Mở lại app: còn {reloaded} gói trong hàng đợi — bấm Tiếp tục để cài"
                log.info(self._pause_reason)

    # ------------------------------------------------------------ public API

    def enqueue(self, package_id: int, confirm_missing_base: bool = False) -> None:
        """Queue a PARSED/FAILED/SENT package. Raises MissingBase, InvalidTransition, PackageNotFound.

        Check + status change + append happen under the queue lock, so a concurrent cancel() sees
        either "not queued yet" (and refuses) or the job in `_pending` (and removes it) — never half.
        """
        with self._cond:
            pkg = self.catalog.get(package_id)
            if pkg is None:
                raise PackageNotFound(package_id)
            if not can_transition(pkg.status, S.QUEUED) or any(j.package_id == package_id for j in self._pending):
                raise InvalidTransition(pkg.status, S.QUEUED)
            if pkg.pkg_kind in (PkgKind.UPDATE, PkgKind.DLC) and not confirm_missing_base:
                if not (pkg.title_id and self.catalog.has_base(pkg.title_id)):
                    raise MissingBase(package_id, pkg.title_id)
                # include_hidden: a base the user hid after installing it is still on the PS5
                if not any(
                    p.pkg_kind is PkgKind.BASE and p.status in _BASE_READY
                    for p in self.catalog.list_title(pkg.title_id, include_hidden=True)
                ):
                    raise MissingBase(package_id, pkg.title_id, base_in_catalog=True)
            pkg = self.catalog.set_status(package_id, S.QUEUED)
            self._pending.append(_job_for(pkg))
            self._cond.notify_all()
        self.catalog.log(package_id, "enqueue", "ok", pkg.path.name)

    def enqueue_title(self, title_id: str) -> list[int]:
        """Queue every PARSED/FAILED package of a title, in install order. Returns the queued ids."""
        queued = []
        for pkg in self.catalog.list_title(title_id):
            if pkg.status in (S.PARSED, S.FAILED):
                self.enqueue(pkg.id, confirm_missing_base=True)
                queued.append(pkg.id)
        return queued

    def cancel(self, package_id: int) -> None:
        """Remove a not-yet-sent package from the queue (status back to PARSED).

        Only a QUEUED package can be cancelled: cancelling a FAILED one would silently wipe its error.
        """
        with self._cond:
            if self._current == package_id:
                raise InvalidTransition(S.SENDING, S.PARSED)
            pkg = self.catalog.get(package_id)
            if pkg is None:
                raise PackageNotFound(package_id)
            if pkg.status is not S.QUEUED:
                raise InvalidTransition(pkg.status, S.PARSED)
            self._pending = [j for j in self._pending if j.package_id != package_id]
            self.catalog.set_status(package_id, S.PARSED)
        self.catalog.log(package_id, "cancel", "ok")

    def pause(self, reason: str | None = None) -> None:
        with self._cond:
            self._paused = True
            self._pause_reason = reason
            self._cond.notify_all()

    def resume(self) -> None:
        with self._cond:
            self._paused = False
            self._pause_reason = None
            self._cond.notify_all()

    def snapshot(self) -> QueueSnapshot:
        with self._cond:
            return QueueSnapshot(
                running=self._thread is not None and self._thread.is_alive(),
                paused=self._paused,
                pause_reason=self._pause_reason,
                current_package_id=self._current,
                pending_package_ids=[j.package_id for j in self._ordered_locked()],
            )

    # ------------------------------------------------------------ worker

    def _ordered_locked(self) -> list[_Job]:
        """Pending jobs in the order they will run."""
        remaining = list(self._pending)
        ordered = []
        while remaining:
            job = _next_job(remaining)
            ordered.append(job)
            remaining.remove(job)
        return ordered

    def _gap_remaining_locked(self) -> float:
        if self._last_submit is None:
            return 0.0
        return max(0.0, self._last_submit + self.min_gap_seconds - self._clock())

    def _run(self) -> None:
        while True:
            with self._cond:
                while True:
                    if self._stopping:
                        return
                    if self._paused or not self._pending:
                        self._cond.wait()
                        continue
                    gap = self._gap_remaining_locked()
                    if gap > 0:
                        self._cond.wait(gap)
                        continue
                    break
                job = _next_job(self._pending)
                self._pending.remove(job)
                self._current = job.package_id
            try:
                self._process(job)
            except Exception:
                log.exception("Lỗi không mong đợi khi xử lý gói #%d", job.package_id)
                self._fail(job.package_id, "Lỗi nội bộ khi gửi lệnh cài (xem log)")
            finally:
                with self._cond:
                    self._current = None
                    self._cond.notify_all()

    def _process(self, job: _Job) -> None:
        pkg = self.catalog.get(job.package_id)
        if pkg is None or pkg.status is not S.QUEUED:
            return  # deleted or cancelled meanwhile
        if self.downloads is not None:
            # First thing, so /api/queue never shows the % of an earlier install of this package.
            self.downloads.reset(pkg.token)
        if not pkg.path.is_file():
            self.catalog.set_status(pkg.id, S.FAILED, f"Không còn file {pkg.path.name}")
            self.catalog.log(pkg.id, "install", "failed", "file missing")
            return

        if not self._safe_ping():
            with self._cond:
                self._pending.insert(0, job)
                self._paused = True
                self._pause_reason = OFFLINE_REASON
            self.catalog.log(pkg.id, "install", "waiting", "PS5 offline → tạm dừng hàng đợi")
            log.warning("PS5 không phản hồi — tạm dừng hàng đợi")
            return

        problem = self._safe_preflight()
        if problem:
            with self._cond:
                self._pending.insert(0, job)
                self._paused = True
                self._pause_reason = problem
            self.catalog.log(pkg.id, "install", "waiting", f"Chưa gửi: {problem}")
            log.warning("Không gửi lệnh cài #%d: %s", pkg.id, problem)
            return

        self.catalog.set_status(pkg.id, S.SENDING)
        url = self.url_for_token(pkg.token)
        log.info("Gửi lệnh cài #%d %s → %s", pkg.id, pkg.path.name, url)

        for attempt in (1, 2):
            try:
                try:
                    if self.downloads is not None:
                        token = pkg.token
                        result = self.dpi.submit_install(url, keep_waiting=lambda: self._ps5_downloading(token))
                    else:
                        result = self.dpi.submit_install(url)
                finally:
                    # The gap is measured from the END of a submit: a slow DPI reply must not eat
                    # the rest the PS5 gets before the next command.
                    with self._cond:
                        self._last_submit = self._clock()
            except DpiUnavailable as exc:
                if not exc.sent and attempt == 1 and self._sleep(self.retry_delay_seconds):
                    log.info("Thử lại #%d (lệnh chưa tới PS5): %s", pkg.id, exc)
                    continue
                message = self._download_failure_message(pkg.token) if exc.sent else None
                if not exc.sent:
                    pause = OFFLINE_REASON
                elif message:
                    pause = "PS5 ngừng tải giữa chừng — xem lý do ở gói bị lỗi, xử lý trên PS5 rồi bấm Tiếp tục"
                elif self._never_fetched(pkg.token):
                    message, pause = f"{exc} — {NO_DOWNLOAD_HINT}", NO_DOWNLOAD_PAUSE
                else:
                    pause = "Mất kết nối PS5 khi đang gửi lệnh — kiểm tra PS5 rồi bấm Tiếp tục"
                self._fail(pkg.id, message or str(exc), pause=pause)
                return
            except DpiNotConfigured as exc:
                self._fail(pkg.id, str(exc), pause=str(exc))
                return
            except DpiProtocolError as exc:
                self._fail(pkg.id, str(exc))
                return
            break

        if result.accepted:
            self.catalog.set_status(pkg.id, S.SENT)
            self.catalog.log(pkg.id, "install", "sent", f"{result.message} | {result.raw[:300]}")
            log.info("PS5 đã nhận lệnh cài #%d %s", pkg.id, pkg.path.name)
        else:
            message = result.message
            progress = self.downloads.progress(pkg.token) if self.downloads is not None else None
            if self._never_fetched(pkg.token):
                message = f"{message} — {NO_DOWNLOAD_HINT}"
            elif progress is not None and progress.covered < progress.size:
                message = f"{message} — {PS5_REJECTED_HINT.format(done=_human_bytes(progress.covered))}"
            self._fail(pkg.id, message, raw=result.raw)

    def _fail(self, package_id: int, message: str, pause: str | None = None, raw: str = "") -> None:
        with self._cond:
            pkg = self.catalog.get(package_id)
            if not pause and pkg is not None and pkg.title_id and any(j.title_id == pkg.title_id for j in self._pending):
                pause = SAME_TITLE_PAUSE.format(id=package_id)
        if pause:  # pause FIRST, so nothing else can be picked before the queue is stopped
            self.pause(pause)
        pkg = self.catalog.get(package_id)
        if pkg is not None and pkg.status in (S.SENDING, S.QUEUED):
            self.catalog.set_status(package_id, S.FAILED, message)
        self.catalog.log(package_id, "install", "failed", f"{message} {raw[:300]}".strip())
        log.warning("Cài #%d thất bại: %s", package_id, message)

    def _ps5_downloading(self, token: str) -> bool:
        """keep_waiting for DPI v2: the PS5 is fetching this package and bytes are still flowing."""
        with self._cond:
            if self._stopping:
                return False
        progress = self.downloads.progress(token) if self.downloads is not None else None
        return progress is not None and progress.idle_seconds < DOWNLOAD_STALL_SECONDS

    def _never_fetched(self, token: str) -> bool:
        """True if the pkg server saw no request for this package since the command (tracker present)."""
        return self.downloads is not None and self.downloads.progress(token) is None

    def _download_failure_message(self, token: str) -> str | None:
        """Explain a DPI timeout using what the pkg server saw; None if the PS5 never fetched the file."""
        progress = self.downloads.progress(token) if self.downloads is not None else None
        if progress is None:
            return None
        pct = round(progress.fraction * 100)  # same rounding as the UI
        with self._cond:
            stopping = self._stopping
        if stopping:
            return f"App bị tắt khi PS5 đang tải ({pct}%) — xem trên PS5 trước khi cài lại"
        if progress.fraction >= 0.999:
            return (
                "PS5 đã tải xong file nhưng DPI v2 không trả lời — có thể PS5 vẫn đang cài: "
                "xem Downloads/Notifications trên PS5 trước khi cài lại"
            )
        return (
            f"PS5 đã tải {pct}% rồi ngừng hơn {int(DOWNLOAD_STALL_SECONDS)} giây, DPI v2 chưa trả lời — "
            "xem trên PS5 (đầy bộ nhớ? rớt mạng?) trước khi cài lại"
        )

    def _safe_preflight(self) -> str | None:
        if self.preflight is None:
            return None
        try:
            return self.preflight()
        except Exception:
            log.exception("Kiểm tra mạng trước khi gửi lỗi")
            return None

    def _safe_ping(self) -> bool:
        try:
            return bool(self.dpi.ping())
        except Exception:
            log.exception("DPI ping lỗi")
            return False

    def _sleep(self, seconds: float) -> bool:
        """Interruptible sleep. False if the queue is stopping."""
        with self._cond:
            self._cond.wait_for(lambda: self._stopping, timeout=seconds)
            return not self._stopping


def _job_for(pkg: Package) -> _Job:
    return _Job(package_id=pkg.id, title_id=pkg.title_id, sort_key=install_sort_key(pkg))


def _next_job(pending: list[_Job]) -> _Job:
    """FIFO across titles; within the first job's title, the lowest install order wins."""
    first = pending[0]
    if first.title_id is None:
        return first
    return min((j for j in pending if j.title_id == first.title_id), key=lambda j: j.sort_key)


def _human_bytes(n: int) -> str:
    """'64 KB', '1.5 MB' — short sizes for error messages shown to the user."""
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024))} KB"
    if n < 1024**3:
        return f"{n / 1024**2:.1f} MB"
    return f"{n / 1024**3:.2f} GB"

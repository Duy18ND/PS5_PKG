"""Builds and owns the long-lived pieces: catalog, DPI client, install queue, watcher, ingestor.

If installs cannot be sent yet (DPI v2 submit endpoint not configured), the hub still runs:
cataloging works, the PS5 can be pinged, install endpoints answer 503 with the reason.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ps5hub.catalog import Catalog
from ps5hub.config import Config
from ps5hub.dpi import create_dpi_client
from ps5hub.ingest import Ingestor
from ps5hub.install_queue import InstallQueue
from ps5hub.models import SERVABLE_STATUSES
from ps5hub.netdiag import NetworkDiagnostics, route_problem
from ps5hub.ps5library import DISABLED, LibrarySnapshot, Ps5Library, ftp_fetcher
from ps5hub.server.downloads import DownloadTracker
from ps5hub.server.pkg_server import build_download_url, download_name
from ps5hub.watcher import InboxWatcher

log = logging.getLogger("ps5hub.services")

# Each ping is an empty TCP connection to DPI on the PS5 (CẦN XÁC MINH: how well DPI tolerates them),
# so keep them rare: the UI polls every 15 s and answers are cached for 10 s.
PING_CACHE_SECONDS = 10.0
# "Kiểm tra lại" in the UI may ask for a fresher answer, but never more than one ping per this many seconds.
PING_REFRESH_MIN_SECONDS = 3.0


def download_url(catalog: Catalog, host: str, port: int, token: str) -> str:
    """URL sent to DPI: http://<PC>:<port>/pkg/<token>/<name>.pkg.

    The trailing "<name>.pkg" is cosmetic (the server only uses the token) but the real DPI v2 web UI
    expects URLs ending in .pkg — the first real install attempt with a bare /pkg/<token> URL got no
    reply and no download (2026-12-08).
    """
    pkg = catalog.get_by_token(token)
    name = download_name(pkg.path.name) if pkg is not None else None
    return build_download_url(host, port, token, filename=name)


@dataclass
class Services:
    config: Config
    pkg_host: str
    catalog: Catalog
    ingestor: Ingestor
    watcher: InboxWatcher | None
    dpi: object | None = None  # DpiClient
    queue: object | None = None  # InstallQueue
    unavailable_reason: str | None = None  # why dpi/queue is None
    downloads: DownloadTracker = field(default_factory=DownloadTracker)  # what the PS5 fetched (pkg server)
    netdiag: NetworkDiagnostics | None = None  # route / Windows Firewall warnings for the UI
    library: Ps5Library | None = None  # read-only view of the games installed on the PS5 (FTP)
    _ping_lock: threading.Lock = field(default_factory=threading.Lock)
    _ping_cache: tuple[float, bool] | None = None

    # ------------------------------------------------------------ pkg server hooks

    def resolve_token(self, token: str) -> Path | None:
        """TokenResolver for the pkg server: only parsed, valid packages are downloadable."""
        pkg = self.catalog.get_by_token(token)
        if pkg is None or pkg.status not in SERVABLE_STATUSES:
            return None
        return pkg.path

    def url_for_token(self, token: str) -> str:
        return download_url(self.catalog, self.pkg_host, self.config.pkg_server.port, token)

    # ------------------------------------------------------------ DPI status

    def ping_ps5(self, *, refresh: bool = False) -> bool | None:
        """Cached DPI ping (one ping in flight at a time). None = no DPI client.

        refresh=True (user pressed "Kiểm tra lại"): accept a cached answer only if it is younger than
        PING_REFRESH_MIN_SECONDS, so the button cannot flood the PS5.

        While the queue is sending a command no extra connection is opened to DPI (the worker has
        just pinged it itself): the last known answer is returned instead.
        """
        if self.dpi is None:
            return None
        with self._ping_lock:
            now = time.monotonic()
            max_age = PING_REFRESH_MIN_SECONDS if refresh else PING_CACHE_SECONDS
            if self._ping_cache and now - self._ping_cache[0] < max_age:
                return self._ping_cache[1]
            if self._queue_sending():
                return self._ping_cache[1] if self._ping_cache else True
            try:
                online = bool(self.dpi.ping())
            except Exception:
                log.exception("DPI ping lỗi")
                online = False
            self._ping_cache = (time.monotonic(), online)
            return online

    def network_warnings(self, *, refresh: bool = False) -> list[str]:
        """Why the PS5 may be unable to download from the pkg server (route changed, Firewall/Public)."""
        if self.netdiag is None:
            return []
        try:
            return self.netdiag.warnings(refresh=refresh)
        except Exception:  # diagnostics must never break the status endpoint
            log.exception("Lỗi khi kiểm tra mạng")
            return []

    def ps5_library(self, *, refresh: bool = False) -> LibrarySnapshot:
        """Games installed on the PS5 (read-only, cached). Never raises."""
        if self.library is None:
            return DISABLED
        try:
            return self.library.snapshot(refresh=refresh)
        except Exception:  # the library view must never break the UI
            log.exception("Lỗi khi đọc danh sách game trên PS5")
            return LibrarySnapshot(available=False, reason="Lỗi khi đọc danh sách game trên PS5 (xem log)")

    def _queue_sending(self) -> bool:
        if self.queue is None:
            return False
        try:
            return self.queue.snapshot().current_package_id is not None
        except Exception:
            return False

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self.netdiag is not None:
            self.network_warnings()  # first check in the background; problems are logged at startup
        if self.watcher is not None:
            self.ingestor.reconcile_inbox(self.config.paths.inbox_dir)
        if self.queue is not None:
            self.queue.start()
        if self.watcher is not None:
            self.watcher.start()

    def stop(self) -> None:
        if self.watcher is not None:
            self.watcher.stop()
        if self.queue is not None:
            self.queue.stop()


def build_services(config: Config, pkg_host: str, with_watcher: bool = True) -> Services:
    catalog = Catalog(config.paths.db_path, config.paths.icons_dir)
    catalog.init_schema()

    dpi = create_dpi_client(config)  # always built: /api/ps5/status can ping even if installs are off
    downloads = DownloadTracker()
    queue = None
    reason = None
    auto_host = config.pkg_server.bind_host == "auto"
    if config.ps5.dpi_mode == "v2" and not config.ps5.dpi_v2_submit.configured:
        reason = (
            "Chưa cấu hình cách gửi lệnh cài cho DPI v2 (ps5.dpi_v2_submit_path trong config.toml). "
            "Làm T0: mở web UI DPI trên PS5, F12 → Network, bắt request cài gói rồi điền vào config — "
            "hoặc dùng dpi_mode = \"v1\"."
        )
        log.warning(reason)
    else:
        queue = InstallQueue(
            catalog=catalog,
            dpi=dpi,
            url_for_token=lambda t: download_url(catalog, pkg_host, config.pkg_server.port, t),
            min_gap_seconds=config.install.min_gap_seconds,
            downloads=downloads,
            # Checked before every command: a URL on an IP the PS5 cannot reach would only fail on the PS5.
            # Only for bind_host = "auto": an IP pinned by the user may legitimately differ from the route's.
            preflight=(lambda: route_problem(pkg_host, config.ps5.ip)) if auto_host else None,
        )

    ingestor = Ingestor(catalog, queue=queue, auto_install=config.install.auto_install)
    watcher = (
        InboxWatcher(
            config.paths.inbox_dir,
            on_ready=ingestor.handle_ready,
            on_removed=ingestor.handle_removed,
            stable_seconds=config.watcher.stable_seconds,
        )
        if with_watcher
        else None
    )
    return Services(
        config=config,
        pkg_host=pkg_host,
        catalog=catalog,
        ingestor=ingestor,
        watcher=watcher,
        dpi=dpi,
        queue=queue,
        unavailable_reason=reason,
        downloads=downloads,
        netdiag=NetworkDiagnostics(pkg_host, config.ps5.ip, check_route=auto_host),
        library=(
            Ps5Library(ftp_fetcher(config.ps5.ip, config.ps5.ftp_port), config.paths.data_dir / "tmp")
            if config.ps5.library_check
            else None
        ),
    )

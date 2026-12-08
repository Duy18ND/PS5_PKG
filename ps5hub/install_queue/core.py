"""TODO(T4). Contract:

- Exactly one worker thread → at most one package in SENDING, ever.
- Before each job: dpi.ping(); on failure pause the queue with reason "PS5 chưa sẵn sàng".
- Order within a title_id: PkgKind.install_order, then app_ver ascending.
- Update/DLC without a base in the catalog → needs user confirmation (not auto-sent).
- At least `config.install.min_gap_seconds` between two submits. At most 1 automatic retry.
- Every status change goes through Catalog.set_status (which enforces ALLOWED_TRANSITIONS).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ps5hub.catalog.store import Catalog
from ps5hub.dpi.base import DpiClient


class MissingBase(Exception):
    """enqueue() of an update/DLC whose title has no base package in the catalog.

    The API answers 409 and the UI asks the user; re-calling with confirm_missing_base=True queues it.
    """

    def __init__(self, package_id: int, title_id: str | None) -> None:
        super().__init__(f"Gói #{package_id} ({title_id}) là Update/DLC nhưng chưa có bản Base trong danh mục")
        self.package_id = package_id
        self.title_id = title_id


@dataclass(frozen=True)
class QueueSnapshot:
    running: bool
    paused: bool
    pause_reason: str | None
    current_package_id: int | None
    pending_package_ids: list[int] = field(default_factory=list)


class InstallQueue:
    def __init__(
        self,
        catalog: Catalog,
        dpi: DpiClient,
        url_for_token: Callable[[str], str],
        min_gap_seconds: float,
    ) -> None:
        self.catalog = catalog
        self.dpi = dpi
        self.url_for_token = url_for_token
        self.min_gap_seconds = min_gap_seconds

    def start(self) -> None:
        raise NotImplementedError("T4")

    def stop(self) -> None:
        raise NotImplementedError("T4")

    def enqueue(self, package_id: int, confirm_missing_base: bool = False) -> None:
        """Queue a PARSED/FAILED/SENT package. Raises MissingBase, models.InvalidTransition, PackageNotFound."""
        raise NotImplementedError("T4")

    def enqueue_title(self, title_id: str) -> None:
        """Queue every PARSED package of a title in install order."""
        raise NotImplementedError("T4")

    def cancel(self, package_id: int) -> None:
        """Remove a not-yet-sent package from the queue (status back to PARSED)."""
        raise NotImplementedError("T4")

    def pause(self, reason: str | None = None) -> None:
        raise NotImplementedError("T4")

    def resume(self) -> None:
        raise NotImplementedError("T4")

    def snapshot(self) -> QueueSnapshot:
        raise NotImplementedError("T4")

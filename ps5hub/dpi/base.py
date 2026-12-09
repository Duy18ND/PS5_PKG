"""DpiClient interface.

Clients are synchronous (blocking sockets with timeouts). They are only ever called from the
install queue's single worker thread, which guarantees one command in flight at a time.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import ClassVar

from ps5hub.models import DpiStatus, SubmitResult


KeepWaiting = Callable[[], bool]


class DpiError(Exception):
    """Base error for DPI communication."""


class DpiUnavailable(DpiError):
    """PS5/DPI not reachable (connection refused, timeout) — usually: exploit/etaHEN not loaded.

    `sent` tells whether the install command may have reached the PS5 before the failure. If True,
    the caller must NOT retry automatically: the PS5 may already be installing the package.
    """

    def __init__(self, message: str, sent: bool = False) -> None:
        super().__init__(message)
        self.sent = sent


class DpiNotConfigured(DpiError):
    """The client cannot submit installs yet (e.g. DPI v2 endpoint not configured from T0)."""


class DpiProtocolError(DpiError):
    """DPI answered something we do not understand."""


class DpiClient(ABC):
    mode: ClassVar[str]  # "v1" or "v2"

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    @abstractmethod
    def ping(self) -> bool:
        """True if DPI answers. Must not raise for an offline PS5: return False."""

    @abstractmethod
    def submit_install(self, url: str, keep_waiting: KeepWaiting | None = None) -> SubmitResult:
        """Ask DPI to download+install the pkg at `url`.

        keep_waiting: asked once per second after `timeout` has passed without a reply; True = the PS5
        is visibly busy with this command (downloading it), keep waiting for DPI's real answer.
        Raises DpiUnavailable / DpiProtocolError. A refusal by DPI is SubmitResult(accepted=False).
        """

    def get_status(self) -> DpiStatus | None:
        """Optional progress/status. Default: not supported."""
        return None

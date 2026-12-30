"""Shared data types. Every module talks in these types, so tasks T2–T6 can be built independently.

Do not change field names/meaning without updating docs/ARCHITECTURE.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path


class PkgKind(StrEnum):
    BASE = "base"
    UPDATE = "update"
    DLC = "dlc"
    UNKNOWN = "unknown"

    @classmethod
    def from_category(cls, category: str | None) -> PkgKind:
        """Map PARAM.SFO CATEGORY to a kind: gd → base, gp → update, ac → dlc."""
        return {"gd": cls.BASE, "gp": cls.UPDATE, "ac": cls.DLC}.get((category or "").strip(), cls.UNKNOWN)

    @property
    def install_order(self) -> int:
        """Order inside one title: base first, then update, then dlc, unknown last."""
        return {PkgKind.BASE: 0, PkgKind.UPDATE: 1, PkgKind.DLC: 2, PkgKind.UNKNOWN: 3}[self]


class PackageStatus(StrEnum):
    NEW = "new"  # file seen in inbox, not parsed yet
    PARSED = "parsed"  # metadata read OK, ready to install
    INVALID = "invalid"  # not a valid/complete PS4 pkg — can never be queued
    QUEUED = "queued"  # waiting in the install queue
    SENDING = "sending"  # install URL being submitted to DPI (at most ONE package at a time)
    SENT = "sent"  # DPI accepted the command — NOT proof that the install finished
    FAILED = "failed"  # submit failed / DPI refused
    INSTALLED_VERIFIED = "installed_verified"  # Phase 2: confirmed via FTP /user/appmeta


S = PackageStatus

# Allowed state transitions. Anything else is a bug.
ALLOWED_TRANSITIONS: dict[PackageStatus, frozenset[PackageStatus]] = {
    S.NEW: frozenset({S.PARSED, S.INVALID}),
    S.PARSED: frozenset({S.QUEUED, S.NEW}),
    S.INVALID: frozenset({S.NEW}),  # file changed on disk → re-parse
    S.QUEUED: frozenset({S.SENDING, S.PARSED, S.FAILED}),  # PARSED = cancelled; FAILED = broke before sending
    S.SENDING: frozenset({S.SENT, S.FAILED}),
    # NEW from SENT/INSTALLED_VERIFIED = the file was replaced on disk → treat as a new package.
    S.SENT: frozenset({S.QUEUED, S.INSTALLED_VERIFIED, S.NEW}),  # QUEUED = user re-installs
    S.FAILED: frozenset({S.QUEUED, S.PARSED, S.NEW}),
    S.INSTALLED_VERIFIED: frozenset({S.QUEUED, S.NEW}),
}

del S


# Statuses whose file may be served to the PS5 by the pkg server.
SERVABLE_STATUSES = frozenset(
    {
        PackageStatus.PARSED,
        PackageStatus.QUEUED,
        PackageStatus.SENDING,
        PackageStatus.SENT,
        PackageStatus.FAILED,  # DPI may have started the download before the submit failed/timed out
        PackageStatus.INSTALLED_VERIFIED,
    }
)

# Statuses during which the package belongs to the install queue: never delete/reset under it.
BUSY_STATUSES = frozenset({PackageStatus.QUEUED, PackageStatus.SENDING})


def can_transition(current: PackageStatus, target: PackageStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


class InvalidTransition(Exception):
    def __init__(self, current: PackageStatus, target: PackageStatus) -> None:
        super().__init__(f"Không được chuyển trạng thái {current} → {target}")
        self.current = current
        self.target = target


@dataclass(frozen=True)
class PkgInfo:
    """Metadata read from a PS4 .pkg header + PARAM.SFO (output of pkg.parse_pkg, T2).

    Text fields come from the pkg itself: treat as untrusted (escape before rendering in HTML).
    """

    content_id: str  # e.g. "UP0000-CUSA00000_00-XXXXXXXXXXXXXXXX"
    title_id: str  # e.g. "CUSA00000"
    title: str
    app_ver: str | None  # PARAM.SFO APP_VER, e.g. "01.05"
    version: str | None  # PARAM.SFO VERSION
    category: str | None  # raw PARAM.SFO CATEGORY ("gd" / "gp" / "ac" / ...)
    pkg_kind: PkgKind
    system_ver: int | None  # PARAM.SFO SYSTEM_VER (raw int)
    file_size: int  # bytes on disk
    declared_size: int | None  # total size declared in the header, if known
    icon_png: bytes | None  # ICON0.PNG bytes, None if absent/encrypted


@dataclass
class Package:
    """One .pkg file tracked by the catalog (T5). Row of table `packages`."""

    id: int
    path: Path
    file_size: int
    status: PackageStatus
    token: str  # random, unguessable; download URL = /pkg/<token>. Rotated when the file changes.
    file_mtime_ns: int | None = None  # with file_size: detects a file replaced on disk
    content_id: str | None = None
    title_id: str | None = None
    title: str | None = None
    app_ver: str | None = None
    version: str | None = None
    category: str | None = None
    pkg_kind: PkgKind = PkgKind.UNKNOWN
    icon_path: Path | None = None
    sha256: str | None = None
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    hidden: bool = False  # "Ẩn khỏi danh sách": kept (so the watcher does not re-add it) but not listed


@dataclass(frozen=True)
class SubmitResult:
    """Outcome of DpiClient.submit_install (T4)."""

    accepted: bool  # True = DPI accepted the command (≠ install finished)
    message: str  # human-readable, shown in UI/log
    raw: str = ""  # raw DPI response, kept for debugging


@dataclass(frozen=True)
class DpiStatus:
    """Optional status reported by DPI v2 (T4). Fields stay None when DPI does not report them."""

    busy: bool | None = None
    message: str | None = None
    raw: str = ""

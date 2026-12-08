"""TODO(T5). Contract:

- SQLite at config.paths.db_path; open a connection per call (thread-safe for the queue worker).
- Tables `packages` and `install_log` as described in docs/ARCHITECTURE.md.
- set_status enforces models.ALLOWED_TRANSITIONS (raise InvalidTransition otherwise).
- Tokens: secrets.token_urlsafe(24) — never derived from the path.
- delete() removes the row only; it never deletes the file.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ps5hub.models import Package, PackageStatus, PkgInfo


class DuplicatePackage(Exception):
    """Same content_id + app_ver already in catalog."""

    def __init__(self, existing_id: int) -> None:
        super().__init__(f"Gói trùng với package #{existing_id}")
        self.existing_id = existing_id


@dataclass(frozen=True)
class TitleGroup:
    title_id: str
    title: str | None
    packages: list[Package]  # sorted by install order
    has_base: bool


@dataclass(frozen=True)
class InstallLogEntry:
    id: int
    package_id: int | None
    action: str
    result: str
    message: str
    at: datetime


class Catalog:
    def __init__(self, db_path: Path, icons_dir: Path) -> None:
        self.db_path = db_path
        self.icons_dir = icons_dir

    def init_schema(self) -> None:
        raise NotImplementedError("T5")

    def add_file(self, path: Path) -> Package:
        """Register a file seen in the inbox (status NEW). Returns existing row if path already known."""
        raise NotImplementedError("T5")

    def set_parsed(self, package_id: int, info: PkgInfo) -> Package:
        """Store metadata + icon, status → PARSED. Raises DuplicatePackage."""
        raise NotImplementedError("T5")

    def set_status(self, package_id: int, status: PackageStatus, error: str | None = None) -> Package:
        raise NotImplementedError("T5")

    def get(self, package_id: int) -> Package | None:
        raise NotImplementedError("T5")

    def get_by_token(self, token: str) -> Package | None:
        raise NotImplementedError("T5")

    def list_grouped(self) -> list[TitleGroup]:
        raise NotImplementedError("T5")

    def delete(self, package_id: int) -> None:
        raise NotImplementedError("T5")

    def log(self, package_id: int | None, action: str, result: str, message: str = "") -> None:
        raise NotImplementedError("T5")

    def list_logs(self, limit: int = 200) -> list[InstallLogEntry]:
        raise NotImplementedError("T5")

"""PS4 .pkg header + entry table reader. TODO(T2).

Contract:
- Read only the regions needed via seek; files can be 50 GB+. Never load the whole file.
- Never decrypt anything: an encrypted entry is skipped and reported (icon_png=None etc.).
- Unknown/unsure format details are marked "CẦN XÁC MINH" in code, never guessed silently.
"""

from __future__ import annotations

from pathlib import Path

from ps5hub.models import PkgInfo


class PkgParseError(Exception):
    """File is not a valid PS4 pkg (bad magic, truncated table, missing PARAM.SFO, ...)."""


class PkgIncompleteError(PkgParseError):
    """File is smaller than the size declared in its header — most likely still being copied."""


def parse_pkg(path: Path) -> PkgInfo:
    """Read metadata of a PS4 .pkg without extracting it.

    Raises PkgIncompleteError if the file looks partially copied, PkgParseError for anything else.
    """
    raise NotImplementedError("T2: parse_pkg")


def sha256_file(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    """Hex SHA-256 of a file, streamed in chunks. Slow on big files: call lazily."""
    raise NotImplementedError("T2: sha256_file")

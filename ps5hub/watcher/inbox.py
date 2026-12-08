"""TODO(T5). Contract:

- Watch `inbox_dir` (watchdog or polling) for *.pkg; ignore .part/.crdownload/.tmp.
- A file is "ready" when its size is unchanged for `stable_seconds` AND it can be opened
  exclusively on Windows (no writer still holding it). Only then call `on_ready(path)`.
- Rescan the inbox on start.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


class InboxWatcher:
    def __init__(self, inbox_dir: Path, on_ready: Callable[[Path], None], stable_seconds: float) -> None:
        self.inbox_dir = inbox_dir
        self.on_ready = on_ready
        self.stable_seconds = stable_seconds

    def start(self) -> None:
        raise NotImplementedError("T5")

    def stop(self) -> None:
        raise NotImplementedError("T5")

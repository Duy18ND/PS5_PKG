"""Inbox folder watcher (polling — no extra dependency, reliable on Windows and network drives).

A `.pkg` in the inbox (top level only) is reported to `on_ready(path)` once:
  1. its size and mtime have not changed for `stable_seconds`, and
  2. no other process holds it open (Windows: CreateFileW with share mode 0 succeeds).
Explorer may pre-allocate the full size when a copy starts, so (2) is what really proves the
copy is finished. A file that changes again later is reported again. A file that disappears is
reported to `on_removed(path)`.

Callbacks run on the watcher thread; exceptions in them are logged, never kill the watcher.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("ps5hub.watcher")

IGNORED_PREFIXES = ("~$", ".")


@dataclass(frozen=True)
class _Signature:
    size: int
    mtime_ns: int


@dataclass
class _Pending:
    sig: _Signature
    since: float


def _key(path: Path) -> str:
    """Windows file names are case-insensitive: game.pkg → Game.pkg is a rename, not delete + add."""
    return os.path.normcase(str(path))


def is_candidate(path: Path) -> bool:
    """A `*.pkg` file (any case) that is not hidden/temporary. `.part`/`.tmp` etc. never match."""
    name = path.name
    return name.lower().endswith(".pkg") and not name.startswith(IGNORED_PREFIXES)


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CreateFileW = _kernel32.CreateFileW
    _CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _CreateFileW.restype = wintypes.HANDLE
    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]
    _GENERIC_READ = 0x80000000
    _OPEN_EXISTING = 3
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _INVALID_HANDLE = wintypes.HANDLE(-1).value

    def is_locked(path: Path) -> bool:
        """True if another handle is open on the file (e.g. a copy still writing it)."""
        handle = _CreateFileW(str(path), _GENERIC_READ, 0, None, _OPEN_EXISTING, _FILE_ATTRIBUTE_NORMAL, None)
        if handle == _INVALID_HANDLE or handle is None:
            return True  # sharing violation (32), access denied, vanished... → not ready
        _CloseHandle(handle)
        return False

else:  # pragma: no cover - the tool targets Windows; on POSIX rely on size stability only

    def is_locked(path: Path) -> bool:
        return False


class InboxWatcher:
    def __init__(
        self,
        inbox_dir: Path,
        on_ready: Callable[[Path], None],
        stable_seconds: float,
        on_removed: Callable[[Path], None] | None = None,
        poll_interval: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        lock_check: Callable[[Path], bool] = is_locked,
    ) -> None:
        self.inbox_dir = Path(inbox_dir)
        self.on_ready = on_ready
        self.on_removed = on_removed
        self.stable_seconds = stable_seconds
        self.poll_interval = poll_interval
        self._clock = clock
        self._lock_check = lock_check
        # keyed by _key(path); _paths keeps the spelling last seen on disk
        self._pending: dict[str, _Pending] = {}
        self._done: dict[str, _Signature] = {}
        self._paths: dict[str, Path] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self._thread is not None:
            return
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="inbox-watcher", daemon=True)
        self._thread.start()
        log.info("Đang theo dõi thư mục inbox: %s", self.inbox_dir)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan_once()
            except Exception:  # never let the watcher die
                log.exception("Lỗi khi quét inbox")
            self._stop.wait(self.poll_interval)

    # ------------------------------------------------------------ scanning

    def _list(self) -> dict[str, tuple[Path, _Signature]]:
        found: dict[str, tuple[Path, _Signature]] = {}
        try:
            entries = list(os.scandir(self.inbox_dir))
        except FileNotFoundError:
            return found
        for entry in entries:
            path = Path(entry.path)
            if not is_candidate(path):
                continue
            try:
                if not entry.is_file():
                    continue
                st = entry.stat()
            except OSError:
                continue
            found[_key(path)] = (path, _Signature(st.st_size, st.st_mtime_ns))
        return found

    def scan_once(self) -> None:
        now = self._clock()
        current = self._list()

        for key in [k for k in dict.fromkeys((*self._done, *self._pending)) if k not in current]:
            was_reported = key in self._done
            self._done.pop(key, None)
            self._pending.pop(key, None)
            path = self._paths.pop(key)
            if was_reported and self.on_removed is not None:
                self._call(self.on_removed, path)

        for key, (path, sig) in current.items():
            self._paths[key] = path
            if self._done.get(key) == sig:
                continue
            pending = self._pending.get(key)
            if pending is None or pending.sig != sig:
                self._pending[key] = _Pending(sig, now)
                continue
            if now - pending.since < self.stable_seconds:
                continue
            if self._lock_check(path):
                continue  # still open by the copier — try again next poll
            del self._pending[key]
            self._done[key] = sig
            self._call(self.on_ready, path)

    def _call(self, fn: Callable[[Path], None], path: Path) -> None:
        try:
            fn(path)
        except Exception:
            log.exception("Lỗi khi xử lý %s", path.name)

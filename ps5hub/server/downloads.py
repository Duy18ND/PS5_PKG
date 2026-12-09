"""Which bytes of each package the PS5 has fetched from the pkg server, and when.

Why: etaHEN DPI v2 ("Elf Arsenal") answers the install request only AFTER the PS5 has downloaded the
whole file. For a big game that is minutes, far beyond dpi_timeout. The install queue uses this
tracker to tell "PS5 is busy downloading what we just sent" (keep waiting for DPI's real answer, show
progress) apart from "nothing happened" (DPI/firewall problem → fail as before).

Thread-safe: updated from the pkg server's streaming threads, read by the queue worker and the API.
"""

from __future__ import annotations

import bisect
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DownloadProgress:
    size: int
    covered: int  # distinct bytes sent at least once (the PS5 re-reads the header several times)
    active_streams: int
    idle_seconds: float  # since the last byte/stream event (an open but silent stream does not count)

    @property
    def fraction(self) -> float:
        return min(1.0, self.covered / self.size) if self.size else 1.0


@dataclass
class _Entry:
    size: int
    last_activity: float
    active: int = 0
    ranges: list[list[int]] = field(default_factory=list)  # sorted, merged [start, end)


class DownloadTracker:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, _Entry] = {}

    # ------------------------------------------------------------ pkg server side

    def stream_started(self, token: str, size: int) -> None:
        with self._lock:
            entry = self._entries.get(token)
            if entry is None or entry.size != size:
                entry = self._entries[token] = _Entry(size=size, last_activity=self._clock())
            entry.active += 1
            entry.last_activity = self._clock()

    def bytes_sent(self, token: str, start: int, end: int) -> None:
        if end <= start:
            return
        with self._lock:
            entry = self._entries.get(token)
            if entry is None:
                return
            _add_range(entry.ranges, start, end)
            entry.last_activity = self._clock()

    def stream_ended(self, token: str) -> None:
        with self._lock:
            entry = self._entries.get(token)
            if entry is None:
                return
            entry.active = max(0, entry.active - 1)
            entry.last_activity = self._clock()

    # ------------------------------------------------------------ queue / API side

    def reset(self, token: str) -> None:
        """Forget earlier downloads of this package (called right before a new install command)."""
        with self._lock:
            entry = self._entries.get(token)
            if entry is None:
                return
            if entry.active:  # a stream is still open: keep it counted, drop only the history
                entry.ranges.clear()
            else:
                del self._entries[token]

    def progress(self, token: str) -> DownloadProgress | None:
        """None = the PS5 has not requested this package since the last reset()."""
        with self._lock:
            entry = self._entries.get(token)
            if entry is None:
                return None
            idle = max(0.0, self._clock() - entry.last_activity)
            return DownloadProgress(
                size=entry.size,
                covered=sum(e - s for s, e in entry.ranges),
                active_streams=entry.active,
                idle_seconds=idle,
            )


def _add_range(ranges: list[list[int]], start: int, end: int) -> None:
    """Insert [start, end) into a sorted list of disjoint ranges, merging overlaps and neighbours."""
    i = bisect.bisect_left(ranges, [start, start])
    if i > 0 and ranges[i - 1][1] >= start:
        i -= 1
        start = ranges[i][0]
        end = max(end, ranges[i][1])
        del ranges[i]
    while i < len(ranges) and ranges[i][0] <= end:
        end = max(end, ranges[i][1])
        del ranges[i]
    ranges.insert(i, [start, end])

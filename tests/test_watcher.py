from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from ps5hub.watcher.inbox import InboxWatcher, is_candidate, is_locked


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def setup(tmp_path: Path):
    ready: list[str] = []
    removed: list[str] = []
    locked: set[str] = set()
    clock = Clock()
    w = InboxWatcher(
        tmp_path,
        on_ready=lambda p: ready.append(p.name),
        on_removed=lambda p: removed.append(p.name),
        stable_seconds=5,
        clock=clock,
        lock_check=lambda p: p.name in locked,
    )
    return w, clock, ready, removed, locked


@pytest.mark.parametrize(
    ("name", "ok"),
    [("a.pkg", True), ("A.PKG", True), ("a.pkg.part", False), ("a.crdownload", False), ("a.tmp", False), ("~$a.pkg", False), (".a.pkg", False), ("a.zip", False)],
)
def test_is_candidate(name: str, ok: bool) -> None:
    assert is_candidate(Path(name)) is ok


def test_ready_after_stable_period(tmp_path: Path, setup) -> None:
    w, clock, ready, _, _ = setup
    (tmp_path / "a.pkg").write_bytes(b"1")
    w.scan_once()
    clock.t = 4.9
    w.scan_once()
    assert ready == []
    clock.t = 5.0
    w.scan_once()
    assert ready == ["a.pkg"]
    clock.t = 100
    w.scan_once()
    assert ready == ["a.pkg"]  # reported once


def test_growing_file_resets_timer(tmp_path: Path, setup) -> None:
    w, clock, ready, _, _ = setup
    p = tmp_path / "a.pkg"
    p.write_bytes(b"1")
    w.scan_once()
    clock.t = 4
    p.write_bytes(b"12")
    w.scan_once()
    clock.t = 8
    w.scan_once()
    assert ready == []
    clock.t = 9
    w.scan_once()
    assert ready == ["a.pkg"]


def test_locked_file_waits(tmp_path: Path, setup) -> None:
    w, clock, ready, _, locked = setup
    (tmp_path / "a.pkg").write_bytes(b"1")
    locked.add("a.pkg")
    w.scan_once()
    clock.t = 10
    w.scan_once()
    assert ready == []
    locked.clear()
    w.scan_once()
    assert ready == ["a.pkg"]


def test_changed_after_ready_reported_again(tmp_path: Path, setup) -> None:
    w, clock, ready, _, _ = setup
    p = tmp_path / "a.pkg"
    p.write_bytes(b"1")
    w.scan_once()
    clock.t = 5
    w.scan_once()
    p.write_bytes(b"22")
    w.scan_once()
    clock.t = 10
    w.scan_once()
    assert ready == ["a.pkg", "a.pkg"]


def test_removed(tmp_path: Path, setup) -> None:
    w, clock, ready, removed, _ = setup
    p = tmp_path / "a.pkg"
    p.write_bytes(b"1")
    (tmp_path / "b.pkg").write_bytes(b"1")
    w.scan_once()
    clock.t = 5
    w.scan_once()
    p.unlink()
    (tmp_path / "b.pkg").unlink()
    w.scan_once()
    assert removed == ["a.pkg", "b.pkg"]


def test_removed_before_ready_not_reported(tmp_path: Path, setup) -> None:
    w, _, ready, removed, _ = setup
    p = tmp_path / "a.pkg"
    p.write_bytes(b"1")
    w.scan_once()
    p.unlink()
    w.scan_once()
    assert ready == [] and removed == []


def test_ignores_dirs_and_temp(tmp_path: Path, setup) -> None:
    w, clock, ready, _, _ = setup
    (tmp_path / "dir.pkg").mkdir()
    (tmp_path / "a.pkg.part").write_bytes(b"1")
    w.scan_once()
    clock.t = 10
    w.scan_once()
    assert ready == []


def test_callback_exception_does_not_stop(tmp_path: Path) -> None:
    clock = Clock()
    calls: list[str] = []

    def boom(p: Path) -> None:
        calls.append(p.name)
        raise RuntimeError("x")

    w = InboxWatcher(tmp_path, on_ready=boom, stable_seconds=1, clock=clock, lock_check=lambda p: False)
    (tmp_path / "a.pkg").write_bytes(b"1")
    (tmp_path / "b.pkg").write_bytes(b"1")
    w.scan_once()
    clock.t = 1
    w.scan_once()
    assert sorted(calls) == ["a.pkg", "b.pkg"]


def test_missing_inbox_dir(tmp_path: Path) -> None:
    w = InboxWatcher(tmp_path / "nope", on_ready=lambda p: None, stable_seconds=1)
    w.scan_once()  # no crash


def test_thread_start_stop(tmp_path: Path) -> None:
    ready: list[str] = []
    w = InboxWatcher(tmp_path, on_ready=lambda p: ready.append(p.name), stable_seconds=0.05, poll_interval=0.02)
    w.start()
    try:
        (tmp_path / "a.pkg").write_bytes(b"1")
        deadline = time.monotonic() + 5
        while not ready and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        w.stop()
    assert ready == ["a.pkg"]


@pytest.mark.skipif(os.name != "nt", reason="Windows share-mode check")
def test_is_locked_detects_open_writer(tmp_path: Path) -> None:
    p = tmp_path / "a.pkg"
    p.write_bytes(b"1")
    assert is_locked(p) is False
    with p.open("ab"):
        assert is_locked(p) is True
    assert is_locked(p) is False

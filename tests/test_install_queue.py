from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from ps5hub.catalog import Catalog, PackageNotFound
from ps5hub.dpi import DpiNotConfigured, DpiProtocolError, DpiUnavailable
from ps5hub.install_queue import InstallQueue, MissingBase
from ps5hub.models import InvalidTransition, PackageStatus, PkgInfo, PkgKind, SubmitResult

S = PackageStatus


class FakeDpi:
    timeout = 1.0

    def __init__(self) -> None:
        self.online = True
        self.submitted: list[str] = []
        self.results: list[object] = []  # SubmitResult or Exception, consumed in order
        self.in_flight = 0
        self.max_in_flight = 0
        self.delay = 0.0
        self.lock = threading.Lock()

    def ping(self) -> bool:
        return self.online

    def submit_install(self, url: str) -> SubmitResult:
        with self.lock:
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                time.sleep(self.delay)
            self.submitted.append(url)
            outcome = self.results.pop(0) if self.results else SubmitResult(True, "ok", '{"res":"0"}')
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        finally:
            with self.lock:
                self.in_flight -= 1


@pytest.fixture
def catalog(tmp_path: Path) -> Catalog:
    c = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    c.init_schema()
    return c


@pytest.fixture
def dpi() -> FakeDpi:
    return FakeDpi()


@pytest.fixture
def make_queue(catalog: Catalog, dpi: FakeDpi):
    queues: list[InstallQueue] = []

    def make(**kw) -> InstallQueue:
        q = InstallQueue(
            catalog,
            dpi,
            url_for_token=lambda t: f"http://pc/pkg/{t}",
            min_gap_seconds=kw.pop("min_gap_seconds", 0),
            retry_delay_seconds=kw.pop("retry_delay_seconds", 0.01),
            **kw,
        )
        queues.append(q)
        return q

    yield make
    for q in queues:
        q.stop()


_counter = [0]


def add(catalog: Catalog, tmp_path: Path, kind: PkgKind = PkgKind.BASE, title_id="CUSA12345", app_ver="01.00") -> int:
    _counter[0] += 1
    p = tmp_path / f"p{_counter[0]}.pkg"
    p.write_bytes(b"x")
    pkg = catalog.add_file(p)
    catalog.set_parsed(
        pkg.id,
        PkgInfo(
            content_id=f"UP0000-{title_id}_00-C{_counter[0]:015d}",
            title_id=title_id,
            title="T",
            app_ver=app_ver,
            version="01.00",
            category={PkgKind.BASE: "gd", PkgKind.UPDATE: "gp", PkgKind.DLC: "ac"}.get(kind, "zz"),
            pkg_kind=kind,
            system_ver=0,
            file_size=1,
            declared_size=1,
            icon_png=None,
        ),
    )
    return pkg.id


def wait_for(cond, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > deadline:
            raise AssertionError("timeout")
        time.sleep(0.01)


def status(catalog: Catalog, pid: int) -> PackageStatus:
    return catalog.get(pid).status


# ---------------------------------------------------------------- happy path


def test_install_one(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.SENT)
    token = catalog.get(pid).token
    assert dpi.submitted == [f"http://pc/pkg/{token}"]
    wait_for(lambda: any(e.result == "sent" for e in catalog.list_logs()))  # log is written just after SENT


def test_order_within_title(catalog, tmp_path, dpi, make_queue) -> None:
    dlc = add(catalog, tmp_path, PkgKind.DLC)
    upd2 = add(catalog, tmp_path, PkgKind.UPDATE, app_ver="01.10")
    upd1 = add(catalog, tmp_path, PkgKind.UPDATE, app_ver="01.05")
    base = add(catalog, tmp_path)
    q = make_queue()
    for pid in (dlc, upd2, upd1, base):  # enqueued in the wrong order on purpose (user confirmed each warning)
        q.enqueue(pid, confirm_missing_base=True)
    assert q.snapshot().pending_package_ids == [base, upd1, upd2, dlc]
    q.start()
    wait_for(lambda: len(dpi.submitted) == 4)
    tokens = [catalog.get(i).token for i in (base, upd1, upd2, dlc)]
    assert dpi.submitted == [f"http://pc/pkg/{t}" for t in tokens]


def test_fifo_across_titles(catalog, tmp_path, dpi, make_queue) -> None:
    a = add(catalog, tmp_path, title_id="CUSA00001")
    b = add(catalog, tmp_path, title_id="CUSA00002")
    q = make_queue()
    q.enqueue(b)
    q.enqueue(a)
    assert q.snapshot().pending_package_ids == [b, a]


def test_never_two_in_flight(catalog, tmp_path, dpi, make_queue) -> None:
    dpi.delay = 0.05
    ids = [add(catalog, tmp_path, title_id=f"CUSA{i:05d}") for i in range(6)]
    q = make_queue()
    q.start()
    threads = [threading.Thread(target=q.enqueue, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wait_for(lambda: all(status(catalog, i) is S.SENT for i in ids))
    assert dpi.max_in_flight == 1


def test_min_gap_between_submits(catalog, tmp_path, dpi, make_queue) -> None:
    ids = [add(catalog, tmp_path, title_id=f"CUSA{i:05d}") for i in range(3)]
    q = make_queue(min_gap_seconds=0.2)
    stamps: list[float] = []
    real = dpi.submit_install

    def stamped(url):
        stamps.append(time.monotonic())
        return real(url)

    dpi.submit_install = stamped
    for i in ids:
        q.enqueue(i)
    q.start()
    wait_for(lambda: len(stamps) == 3)
    assert stamps[1] - stamps[0] >= 0.19 and stamps[2] - stamps[1] >= 0.19


# ---------------------------------------------------------------- enqueue rules


def test_missing_base(catalog, tmp_path, make_queue) -> None:
    upd = add(catalog, tmp_path, PkgKind.UPDATE)
    q = make_queue()
    with pytest.raises(MissingBase):
        q.enqueue(upd)
    assert status(catalog, upd) is S.PARSED
    q.enqueue(upd, confirm_missing_base=True)
    assert status(catalog, upd) is S.QUEUED


def test_update_with_base_needs_no_confirmation(catalog, tmp_path, make_queue) -> None:
    base = add(catalog, tmp_path)
    catalog.set_status(base, S.QUEUED)
    catalog.set_status(base, S.SENDING)
    catalog.set_status(base, S.SENT)  # base already sent to the PS5
    upd = add(catalog, tmp_path, PkgKind.UPDATE, app_ver="01.05")
    make_queue().enqueue(upd)
    assert status(catalog, upd) is S.QUEUED


def test_enqueue_rejects_bad_states(catalog, tmp_path, make_queue) -> None:
    q = make_queue()
    with pytest.raises(PackageNotFound):
        q.enqueue(999)
    p = tmp_path / "junk.pkg"
    p.write_bytes(b"x")
    junk = catalog.add_file(p)
    catalog.set_status(junk.id, S.INVALID, "bad")
    with pytest.raises(InvalidTransition):
        q.enqueue(junk.id)
    new = catalog.add_file(tmp_path / "junk.pkg")
    assert new.id == junk.id
    pid = add(catalog, tmp_path)
    q.enqueue(pid)
    with pytest.raises(InvalidTransition):
        q.enqueue(pid)  # already queued
    assert q.snapshot().pending_package_ids == [pid]


def test_enqueue_title(catalog, tmp_path, make_queue) -> None:
    upd = add(catalog, tmp_path, PkgKind.UPDATE, app_ver="01.05")
    base = add(catalog, tmp_path)
    add(catalog, tmp_path, title_id="CUSA99999")
    q = make_queue()
    assert sorted(q.enqueue_title("CUSA12345")) == sorted([base, upd])
    assert q.snapshot().pending_package_ids == [base, upd]


def test_cancel(catalog, tmp_path, make_queue) -> None:
    pid = add(catalog, tmp_path)
    q = make_queue()
    q.enqueue(pid)
    q.cancel(pid)
    assert status(catalog, pid) is S.PARSED
    assert q.snapshot().pending_package_ids == []


def test_cannot_cancel_while_sending(catalog, tmp_path, dpi, make_queue) -> None:
    dpi.delay = 0.3
    pid = add(catalog, tmp_path)
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: q.snapshot().current_package_id == pid)
    with pytest.raises(InvalidTransition):
        q.cancel(pid)


# ---------------------------------------------------------------- PS5 offline / failures


def test_offline_pauses_and_keeps_job(catalog, tmp_path, dpi, make_queue) -> None:
    dpi.online = False
    pid = add(catalog, tmp_path)
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: q.snapshot().paused)
    snap = q.snapshot()
    assert "chưa sẵn sàng" in snap.pause_reason
    assert snap.pending_package_ids == [pid]
    assert status(catalog, pid) is S.QUEUED
    assert dpi.submitted == []
    dpi.online = True
    q.resume()
    wait_for(lambda: status(catalog, pid) is S.SENT)


def test_refused_fails_but_queue_continues(catalog, tmp_path, dpi, make_queue) -> None:
    a = add(catalog, tmp_path, title_id="CUSA00001")
    b = add(catalog, tmp_path, title_id="CUSA00002")
    dpi.results = [SubmitResult(False, "DPI v1 từ chối (res=5)", '{"res":"5"}')]
    q = make_queue()
    q.enqueue(a)
    q.enqueue(b)
    q.start()
    wait_for(lambda: status(catalog, b) is S.SENT)
    pkg = catalog.get(a)
    assert pkg.status is S.FAILED and "res=5" in pkg.error


def test_retry_once_when_not_sent(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    dpi.results = [DpiUnavailable("refused", sent=False)]
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.SENT)
    assert len(dpi.submitted) == 2


def test_no_retry_when_maybe_sent(catalog, tmp_path, dpi, make_queue) -> None:
    """Timeout after sending: the PS5 may be installing → never send the same command again."""
    a = add(catalog, tmp_path, title_id="CUSA00001")
    b = add(catalog, tmp_path, title_id="CUSA00002")
    dpi.results = [DpiUnavailable("timeout", sent=True)]
    q = make_queue()
    q.enqueue(a)
    q.enqueue(b)
    q.start()
    wait_for(lambda: status(catalog, a) is S.FAILED)
    wait_for(lambda: q.snapshot().paused)
    assert len(dpi.submitted) == 1
    assert status(catalog, b) is S.QUEUED  # the rest is not burned through


def test_retry_only_once(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    dpi.results = [DpiUnavailable("refused", sent=False), DpiUnavailable("refused", sent=False)]
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.FAILED)
    assert len(dpi.submitted) == 2
    assert q.snapshot().paused


def test_protocol_error_fails(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    dpi.results = [DpiProtocolError("weird reply")]
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.FAILED)
    assert catalog.get(pid).error == "weird reply"


def test_not_configured_pauses(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    dpi.results = [DpiNotConfigured("chưa cấu hình")]
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.FAILED)
    assert q.snapshot().paused


def test_unexpected_exception_does_not_kill_worker(catalog, tmp_path, dpi, make_queue) -> None:
    a = add(catalog, tmp_path, title_id="CUSA00001")
    b = add(catalog, tmp_path, title_id="CUSA00002")
    dpi.results = [RuntimeError("boom")]
    q = make_queue()
    q.enqueue(a)
    q.enqueue(b)
    q.start()
    wait_for(lambda: status(catalog, b) is S.SENT)
    assert status(catalog, a) is S.FAILED
    assert q.snapshot().running


def test_file_deleted_before_send(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    q = make_queue()
    q.enqueue(pid)
    catalog.get(pid).path.unlink()
    q.start()
    wait_for(lambda: status(catalog, pid) is S.FAILED)
    assert dpi.submitted == []


def test_failed_can_be_requeued(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    dpi.results = [SubmitResult(False, "no", "")]
    q = make_queue()
    q.start()
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.FAILED)
    q.enqueue(pid)
    wait_for(lambda: status(catalog, pid) is S.SENT)


# ---------------------------------------------------------------- pause / restart


def test_pause_resume(catalog, tmp_path, dpi, make_queue) -> None:
    pid = add(catalog, tmp_path)
    q = make_queue()
    q.pause("test")
    q.start()
    q.enqueue(pid)
    time.sleep(0.1)
    assert dpi.submitted == []
    q.resume()
    wait_for(lambda: status(catalog, pid) is S.SENT)


def test_recover_after_restart(catalog, tmp_path, dpi, make_queue) -> None:
    sending = add(catalog, tmp_path, title_id="CUSA00001")
    queued = add(catalog, tmp_path, title_id="CUSA00002")
    for st in (S.QUEUED, S.SENDING):
        catalog.set_status(sending, st)
    catalog.set_status(queued, S.QUEUED)

    q = make_queue()
    q.start()
    snap = q.snapshot()
    assert status(catalog, sending) is S.FAILED
    assert snap.paused and "Mở lại app" in snap.pause_reason  # nothing sent until the user says so
    assert snap.pending_package_ids == [queued]
    time.sleep(0.05)
    assert dpi.submitted == []
    q.resume()
    wait_for(lambda: status(catalog, queued) is S.SENT)


def test_stop_is_prompt(catalog, make_queue) -> None:
    q = make_queue()
    q.start()
    t0 = time.monotonic()
    q.stop()
    assert time.monotonic() - t0 < 1
    assert not q.snapshot().running

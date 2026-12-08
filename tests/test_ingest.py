from __future__ import annotations

from pathlib import Path

import pytest

from ps5hub.catalog import Catalog
from ps5hub.ingest import Ingestor
from ps5hub.install_queue import MissingBase
from ps5hub.models import PackageStatus, PkgKind
from tests.pkgbuilder import PkgSpec, build_pkg, default_sfo

S = PackageStatus


class FakeQueue:
    def __init__(self, catalog: Catalog, missing_base: bool = False) -> None:
        self.catalog = catalog
        self.missing_base = missing_base
        self.enqueued: list[int] = []

    def enqueue(self, package_id: int, confirm_missing_base: bool = False) -> None:
        if self.missing_base and not confirm_missing_base:
            raise MissingBase(package_id, "CUSA12345")
        self.catalog.set_status(package_id, S.QUEUED)
        self.enqueued.append(package_id)


@pytest.fixture
def catalog(tmp_path: Path) -> Catalog:
    c = Catalog(tmp_path / "db.sqlite3", tmp_path / "icons")
    c.init_schema()
    return c


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    d = tmp_path / "inbox"
    d.mkdir()
    return d


def put(inbox: Path, name: str, data: bytes) -> Path:
    p = inbox / name
    p.write_bytes(data)
    return p


def test_valid_pkg_parsed(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "game.pkg", build_pkg(PkgSpec.game()))
    Ingestor(catalog).handle_ready(p)
    pkg = catalog.get_by_path(p)
    assert pkg.status is S.PARSED
    assert pkg.title == "Test Game ✓" and pkg.pkg_kind is PkgKind.BASE
    assert pkg.icon_path is not None
    assert catalog.list_logs()[0].result == "ok"


def test_invalid_file(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "junk.pkg", b"not a pkg" * 100)
    Ingestor(catalog).handle_ready(p)
    pkg = catalog.get_by_path(p)
    assert pkg.status is S.INVALID
    assert "magic" in pkg.error


def test_incomplete_stays_new_then_completes(catalog: Catalog, inbox: Path) -> None:
    data = build_pkg(PkgSpec.game())
    p = put(inbox, "game.pkg", data[:-10])
    ing = Ingestor(catalog)
    ing.handle_ready(p)
    pkg = catalog.get_by_path(p)
    assert pkg.status is S.NEW
    assert "chưa đủ dữ liệu" in pkg.error
    p.write_bytes(data)  # copy finished → watcher reports it again
    ing.handle_ready(p)
    pkg = catalog.get_by_path(p)
    assert pkg.status is S.PARSED and pkg.error is None


def test_duplicate_becomes_invalid(catalog: Catalog, inbox: Path) -> None:
    data = build_pkg(PkgSpec.game())
    ing = Ingestor(catalog)
    ing.handle_ready(put(inbox, "a.pkg", data))
    ing.handle_ready(put(inbox, "b.pkg", data))
    b = catalog.get_by_path(inbox / "b.pkg")
    assert b.status is S.INVALID
    assert "Trùng" in b.error and "a.pkg" in b.error


def test_same_file_twice_is_noop(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "a.pkg", build_pkg(PkgSpec.game()))
    ing = Ingestor(catalog)
    ing.handle_ready(p)
    ing.handle_ready(p)
    assert len(catalog.list_all()) == 1
    assert len(catalog.list_logs()) == 1


def test_auto_install(catalog: Catalog, inbox: Path) -> None:
    q = FakeQueue(catalog)
    p = put(inbox, "a.pkg", build_pkg(PkgSpec.game()))
    Ingestor(catalog, queue=q, auto_install=True).handle_ready(p)
    assert catalog.get_by_path(p).status is S.QUEUED
    assert len(q.enqueued) == 1


def test_auto_install_off_by_default(catalog: Catalog, inbox: Path) -> None:
    q = FakeQueue(catalog)
    p = put(inbox, "a.pkg", build_pkg(PkgSpec.game()))
    Ingestor(catalog, queue=q).handle_ready(p)
    assert q.enqueued == []


def test_auto_install_missing_base_left_parsed(catalog: Catalog, inbox: Path) -> None:
    q = FakeQueue(catalog, missing_base=True)
    p = put(inbox, "upd.pkg", build_pkg(PkgSpec.game(default_sfo(CATEGORY="gp"))))
    Ingestor(catalog, queue=q, auto_install=True).handle_ready(p)
    assert catalog.get_by_path(p).status is S.PARSED
    assert catalog.list_logs()[0].result == "skipped"


def test_removed_unsent_deleted_from_catalog(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "a.pkg", build_pkg(PkgSpec.game()))
    ing = Ingestor(catalog)
    ing.handle_ready(p)
    p.unlink()
    ing.handle_removed(p)
    assert catalog.list_all() == []


def test_removed_after_send_kept_as_history(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "a.pkg", build_pkg(PkgSpec.game()))
    ing = Ingestor(catalog)
    ing.handle_ready(p)
    pkg = catalog.get_by_path(p)
    for st in (S.QUEUED, S.SENDING, S.SENT):
        catalog.set_status(pkg.id, st)
    p.unlink()
    ing.handle_removed(p)
    pkg = catalog.get(pkg.id)
    assert pkg.status is S.SENT
    assert "xóa" in pkg.error


def test_rescan_invalid_after_fix(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "a.pkg", b"junk" * 1000)
    ing = Ingestor(catalog)
    ing.handle_ready(p)
    pkg = catalog.get_by_path(p)
    assert pkg.status is S.INVALID
    ing.rescan(pkg.id)  # same bytes → still invalid
    assert catalog.get(pkg.id).status is S.INVALID
    p.write_bytes(build_pkg(PkgSpec.game()))
    ing.rescan(pkg.id)
    assert catalog.get(pkg.id).status is S.PARSED


def test_rescan_missing_file(catalog: Catalog, inbox: Path) -> None:
    p = put(inbox, "a.pkg", build_pkg(PkgSpec.game()))
    ing = Ingestor(catalog)
    ing.handle_ready(p)
    p.unlink()
    with pytest.raises(FileNotFoundError):
        ing.rescan(catalog.get_by_path(p).id)

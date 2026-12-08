from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from ps5hub.catalog import Catalog, DuplicatePackage, PackageNotFound
from ps5hub.models import InvalidTransition, PackageStatus, PkgInfo, PkgKind

S = PackageStatus


def info(**kw) -> PkgInfo:
    base = dict(
        content_id="UP0000-CUSA12345_00-TESTGAME00000000",
        title_id="CUSA12345",
        title="Test Game",
        app_ver="01.00",
        version="01.00",
        category="gd",
        pkg_kind=PkgKind.BASE,
        system_ver=0,
        file_size=100,
        declared_size=100,
        icon_png=b"\x89PNG\r\n\x1a\nfake",
    )
    base.update(kw)
    return PkgInfo(**base)


@pytest.fixture
def catalog(tmp_path: Path) -> Catalog:
    c = Catalog(tmp_path / "data" / "db.sqlite3", tmp_path / "data" / "icons")
    c.init_schema()
    return c


def mkfile(tmp_path: Path, name: str, data: bytes = b"x" * 100) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_add_file_new_and_idempotent(catalog: Catalog, tmp_path: Path) -> None:
    p = mkfile(tmp_path, "a.pkg")
    pkg = catalog.add_file(p)
    assert pkg.status is S.NEW
    assert pkg.file_size == 100
    assert len(pkg.token) >= 32
    again = catalog.add_file(p)
    assert again.id == pkg.id and again.token == pkg.token


def test_path_case_insensitive_on_windows(catalog: Catalog, tmp_path: Path) -> None:
    p = mkfile(tmp_path, "Game.pkg")
    a = catalog.add_file(p)
    b = catalog.get_by_path(tmp_path / ("GAME.PKG" if os.name == "nt" else "Game.pkg"))
    assert b is not None and b.id == a.id


def test_tokens_unique(catalog: Catalog, tmp_path: Path) -> None:
    tokens = {catalog.add_file(mkfile(tmp_path, f"{i}.pkg")).token for i in range(20)}
    assert len(tokens) == 20


def test_set_parsed_stores_metadata_and_icon(catalog: Catalog, tmp_path: Path) -> None:
    pkg = catalog.add_file(mkfile(tmp_path, "a.pkg"))
    parsed = catalog.set_parsed(pkg.id, info())
    assert parsed.status is S.PARSED
    assert parsed.title == "Test Game" and parsed.pkg_kind is PkgKind.BASE
    assert parsed.icon_path is not None and parsed.icon_path.read_bytes().startswith(b"\x89PNG")
    assert catalog.get_by_token(pkg.token).id == pkg.id


def test_set_parsed_without_icon(catalog: Catalog, tmp_path: Path) -> None:
    pkg = catalog.add_file(mkfile(tmp_path, "a.pkg"))
    assert catalog.set_parsed(pkg.id, info(icon_png=None)).icon_path is None


def test_duplicate_detection(catalog: Catalog, tmp_path: Path) -> None:
    a = catalog.add_file(mkfile(tmp_path, "a.pkg"))
    catalog.set_parsed(a.id, info())
    b = catalog.add_file(mkfile(tmp_path, "b.pkg"))
    with pytest.raises(DuplicatePackage) as exc:
        catalog.set_parsed(b.id, info())
    assert exc.value.existing_id == a.id
    assert catalog.get(b.id).status is S.NEW
    # a different version of the same game is not a duplicate
    assert catalog.set_parsed(b.id, info(app_ver="01.05")).status is S.PARSED


def test_set_status_enforces_transitions(catalog: Catalog, tmp_path: Path) -> None:
    pkg = catalog.add_file(mkfile(tmp_path, "a.pkg"))
    with pytest.raises(InvalidTransition):
        catalog.set_status(pkg.id, S.QUEUED)  # must be parsed first
    catalog.set_status(pkg.id, S.INVALID, "bad")
    assert catalog.get(pkg.id).error == "bad"
    with pytest.raises(InvalidTransition):
        catalog.set_status(pkg.id, S.QUEUED)  # invalid can never be queued
    with pytest.raises(PackageNotFound):
        catalog.set_status(9999, S.NEW)


def test_status_change_is_atomic_across_threads(catalog: Catalog, tmp_path: Path) -> None:
    """Many threads race to move one package QUEUED→SENDING: exactly one may win."""
    pkg = catalog.add_file(mkfile(tmp_path, "a.pkg"))
    catalog.set_parsed(pkg.id, info())
    catalog.set_status(pkg.id, S.QUEUED)
    wins: list[int] = []
    barrier = threading.Barrier(8)

    def worker(i: int) -> None:
        barrier.wait()
        try:
            catalog.set_status(pkg.id, S.SENDING)
            wins.append(i)
        except InvalidTransition:
            pass

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1


def test_register_changed_file_resets_to_new_with_new_token(catalog: Catalog, tmp_path: Path) -> None:
    p = mkfile(tmp_path, "a.pkg")
    st = p.stat()
    pkg = catalog.register_file(p, st.st_size, st.st_mtime_ns).package
    catalog.set_parsed(pkg.id, info())
    reg = catalog.register_file(p, st.st_size, st.st_mtime_ns)
    assert reg.needs_parse is False
    reg = catalog.register_file(p, st.st_size + 1, st.st_mtime_ns + 1)
    assert reg.needs_parse is True
    assert reg.package.status is S.NEW
    assert reg.package.token != pkg.token
    assert reg.package.title_id is None
    assert not catalog.icon_file(pkg.id).exists()


def test_register_changed_file_while_queued_is_left_alone(catalog: Catalog, tmp_path: Path) -> None:
    p = mkfile(tmp_path, "a.pkg")
    pkg = catalog.add_file(p)
    catalog.set_parsed(pkg.id, info())
    catalog.set_status(pkg.id, S.QUEUED)
    reg = catalog.register_file(p, 1, 1)
    assert reg.needs_parse is False
    assert reg.package.status is S.QUEUED
    assert reg.package.token == pkg.token


def test_list_grouped_install_order(catalog: Catalog, tmp_path: Path) -> None:
    def add(name: str, **kw) -> None:
        pkg = catalog.add_file(mkfile(tmp_path, name))
        catalog.set_parsed(pkg.id, info(**kw))

    add("dlc.pkg", content_id="UP0000-CUSA12345_00-DLC0000000000001", pkg_kind=PkgKind.DLC, category="ac", title="DLC pack")
    add("upd2.pkg", content_id="UP0000-CUSA12345_00-TESTGAME00000000", app_ver="01.10", pkg_kind=PkgKind.UPDATE, category="gp")
    add("base.pkg")
    add("upd1.pkg", content_id="UP0000-CUSA12345_00-TESTGAME00000000", app_ver="01.05", pkg_kind=PkgKind.UPDATE, category="gp")
    add("other.pkg", content_id="UP0000-CUSA99999_00-ANOTHERGAME00000", title_id="CUSA99999", title="Another", pkg_kind=PkgKind.UPDATE, category="gp")
    catalog.add_file(mkfile(tmp_path, "new.pkg"))

    groups = catalog.list_grouped()
    assert [g.title_id for g in groups] == ["CUSA99999", "CUSA12345"]  # "Another" < "Test Game"
    main = groups[1]
    assert main.title == "Test Game"  # base title wins over DLC title
    assert main.has_base is True
    assert [p.path.name for p in main.packages] == ["base.pkg", "upd1.pkg", "upd2.pkg", "dlc.pkg"]
    assert groups[0].has_base is False
    assert [p.path.name for p in catalog.list_ungrouped()] == ["new.pkg"]
    assert catalog.has_base("CUSA12345") and not catalog.has_base("CUSA99999")


def test_delete_keeps_file_and_removes_icon(catalog: Catalog, tmp_path: Path) -> None:
    p = mkfile(tmp_path, "a.pkg")
    pkg = catalog.add_file(p)
    catalog.set_parsed(pkg.id, info())
    catalog.log(pkg.id, "parse", "ok")
    catalog.delete(pkg.id)
    assert catalog.get(pkg.id) is None
    assert p.exists()
    assert not catalog.icon_file(pkg.id).exists()
    assert catalog.list_logs()[0].package_id is None  # log kept, FK nulled


def test_logs_newest_first_and_limit(catalog: Catalog) -> None:
    for i in range(5):
        catalog.log(None, "a", "ok", str(i))
    logs = catalog.list_logs(3)
    assert [e.message for e in logs] == ["4", "3", "2"]


def test_schema_reopen(tmp_path: Path) -> None:
    db, icons = tmp_path / "db.sqlite3", tmp_path / "icons"
    c1 = Catalog(db, icons)
    c1.init_schema()
    pkg = c1.add_file(mkfile(tmp_path, "a.pkg"))
    c2 = Catalog(db, icons)
    c2.init_schema()
    assert c2.get(pkg.id).token == pkg.token

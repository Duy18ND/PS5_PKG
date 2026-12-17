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


def test_portable_folder_move_relocates_sent_and_invalid_without_duplicate(tmp_path: Path) -> None:
    import shutil
    from ps5hub.watcher import InboxWatcher

    old_root = tmp_path / "OldDir" / "PS5"
    (old_root / "inbox").mkdir(parents=True)
    cat_old = Catalog(old_root / "data" / "db.sqlite3", old_root / "data" / "icons")
    cat_old.init_schema()
    ing_old = Ingestor(cat_old)

    game_old = put(old_root / "inbox", "PS5-Xplorer.pkg", build_pkg(PkgSpec.game()))
    bad_old = put(old_root / "inbox", "FC27Unlock.pkg", b"\x7fFIH" + b"\x00" * 128)
    ing_old.handle_ready(game_old)
    ing_old.handle_ready(bad_old)
    sent_id = cat_old.get_by_path(game_old).id
    bad_id = cat_old.get_by_path(bad_old).id
    for st in (S.QUEUED, S.SENDING, S.SENT):
        cat_old.set_status(sent_id, st)

    # User moves the entire portable folder while the app is closed.
    new_root = tmp_path / "NewDir" / "Tool" / "PS5"
    new_root.parent.mkdir(parents=True)
    shutil.move(str(old_root), str(new_root))

    cat_new = Catalog(new_root / "data" / "db.sqlite3", new_root / "data" / "icons")
    cat_new.init_schema()
    ing_new = Ingestor(cat_new)
    ing_new.reconcile_inbox(new_root / "inbox")

    watcher = InboxWatcher(
        new_root / "inbox",
        on_ready=ing_new.handle_ready,
        on_removed=ing_new.handle_removed,
        stable_seconds=0.0,
        lock_check=lambda _: False,
    )
    watcher.scan_once()
    watcher.scan_once()

    pkgs = cat_new.list_all()
    assert [p.id for p in pkgs] == [sent_id, bad_id]
    sent_pkg = cat_new.require(sent_id)
    assert sent_pkg.status is S.SENT and sent_pkg.error is None
    assert sent_pkg.path == new_root / "inbox" / "PS5-Xplorer.pkg"
    assert sent_pkg.icon_path == new_root / "data" / "icons" / f"{sent_id}.png"
    assert sent_pkg.icon_path.is_file()
    bad_pkg = cat_new.require(bad_id)
    assert bad_pkg.status is S.INVALID
    assert bad_pkg.path == new_root / "inbox" / "FC27Unlock.pkg"


def test_portable_folder_copy_relocates_to_new_inbox(tmp_path: Path) -> None:
    import shutil

    src_root = tmp_path / "Src"
    (src_root / "inbox").mkdir(parents=True)
    cat_src = Catalog(src_root / "data" / "db.sqlite3", src_root / "data" / "icons")
    cat_src.init_schema()
    game_src = put(src_root / "inbox", "game.pkg", build_pkg(PkgSpec.game()))
    Ingestor(cat_src).handle_ready(game_src)
    orig_id = cat_src.get_by_path(game_src).id

    # Copy (original folder still exists on disk!)
    dst_root = tmp_path / "Dst"
    shutil.copytree(src_root, dst_root)

    cat_dst = Catalog(dst_root / "data" / "db.sqlite3", dst_root / "data" / "icons")
    cat_dst.init_schema()
    ing_dst = Ingestor(cat_dst)
    ing_dst.reconcile_inbox(dst_root / "inbox")
    ing_dst.handle_ready(dst_root / "inbox" / "game.pkg")

    pkgs = cat_dst.list_all()
    assert len(pkgs) == 1 and pkgs[0].id == orig_id
    assert pkgs[0].status is S.PARSED
    assert pkgs[0].path == dst_root / "inbox" / "game.pkg"


def test_files_deleted_while_app_closed_are_cleaned_and_do_not_block_readd(
    catalog: Catalog, inbox: Path
) -> None:
    ing = Ingestor(catalog)
    game_bytes = build_pkg(PkgSpec.game())
    upd_bytes = build_pkg(PkgSpec.game(default_sfo(CATEGORY="gp", APP_VER="01.01")))

    sent_path = put(inbox, "base.pkg", game_bytes)
    parsed_path = put(inbox, "upd.pkg", upd_bytes)
    bad_path = put(inbox, "junk.pkg", b"junk" * 50)
    for p in (sent_path, parsed_path, bad_path):
        ing.handle_ready(p)
    sent_id = catalog.get_by_path(sent_path).id
    for st in (S.QUEUED, S.SENDING, S.SENT):
        catalog.set_status(sent_id, st)

    # All 3 files deleted while app was closed.
    for p in (sent_path, parsed_path, bad_path):
        p.unlink()

    ing.reconcile_inbox(inbox)
    assert [p.id for p in catalog.list_all()] == [sent_id]
    assert "xóa" in (catalog.require(sent_id).error or "")
    removed_logs_after_first = [e for e in catalog.list_logs() if e.action == "file" and e.result == "removed"]

    # Second startup does not spam duplicate "removed" log entries for history row.
    ing.reconcile_inbox(inbox)
    removed_logs_after_second = [e for e in catalog.list_logs() if e.action == "file" and e.result == "removed"]
    assert len(removed_logs_after_second) == len(removed_logs_after_first)

    # Re-adding the same package under a different filename is NOT blocked by the deleted SENT history row.
    reinstall = put(inbox, "base_reinstall.pkg", game_bytes)
    ing.handle_ready(reinstall)
    readded = catalog.get_by_path(reinstall)
    assert readded is not None and readded.status is S.PARSED


def test_services_start_reconciles_moved_queued_package_before_worker(tmp_path: Path, raw_config: dict) -> None:
    import shutil
    import time
    from ps5hub.config import parse_config
    from ps5hub.models import SubmitResult
    from ps5hub.services import build_services

    old_root = tmp_path / "old"
    cfg_old = parse_config(raw_config, base_dir=old_root)
    cfg_old.paths.inbox_dir.mkdir(parents=True)
    s_old = build_services(cfg_old, "192.168.1.10", with_watcher=False)
    p_old = put(cfg_old.paths.inbox_dir, "queued.pkg", build_pkg(PkgSpec.game()))
    s_old.ingestor.handle_ready(p_old)
    pkg_id = s_old.catalog.get_by_path(p_old).id
    s_old.catalog.set_status(pkg_id, S.QUEUED)

    new_root = tmp_path / "new"
    shutil.move(str(old_root), str(new_root))
    raw_config["ps5"]["dpi_mode"] = "v1"
    cfg_new = parse_config(raw_config, base_dir=new_root)
    s_new = build_services(cfg_new, "192.168.1.10", with_watcher=True)
    s_new.queue.preflight = None
    s_new.dpi.ping = lambda: True
    s_new.dpi.submit_install = lambda url, keep_waiting=None: SubmitResult(True, "ok", '{"res":"0"}')

    s_new.start()
    try:
        assert s_new.catalog.require(pkg_id).path == cfg_new.paths.inbox_dir / "queued.pkg"
        assert s_new.queue.snapshot().paused is True
        s_new.queue.resume()
        deadline = time.monotonic() + 5.0
        while s_new.catalog.require(pkg_id).status is not S.SENT:
            assert time.monotonic() < deadline
            time.sleep(0.02)
    finally:
        s_new.stop()

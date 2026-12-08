from __future__ import annotations

import hashlib
import struct
from pathlib import Path

import pytest

from ps5hub.models import PkgKind
from ps5hub.pkg import PkgIncompleteError, PkgParseError, parse_pkg, sha256_file
from tests.pkgbuilder import TINY_PNG, PkgEntry, PkgSpec, build_pkg, build_sfo, default_sfo


def write(tmp_path: Path, data: bytes, name: str = "game.pkg") -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


# ---------------------------------------------------------------- happy paths


def test_base_game(tmp_path: Path) -> None:
    data = build_pkg(PkgSpec.game())
    info = parse_pkg(write(tmp_path, data))
    assert info.content_id == "UP0000-CUSA12345_00-TESTGAME00000000"
    assert info.title_id == "CUSA12345"
    assert info.title == "Test Game ✓"
    assert info.app_ver == "01.00"
    assert info.version == "01.00"
    assert info.category == "gd"
    assert info.pkg_kind is PkgKind.BASE
    assert info.system_ver == 0x05050000
    assert info.file_size == len(data)
    assert info.declared_size == len(data)
    assert info.icon_png == TINY_PNG


@pytest.mark.parametrize(("category", "kind"), [("gp", PkgKind.UPDATE), ("ac", PkgKind.DLC), ("zz", PkgKind.UNKNOWN)])
def test_kinds(tmp_path: Path, category: str, kind: PkgKind) -> None:
    info = parse_pkg(write(tmp_path, build_pkg(PkgSpec.game(default_sfo(CATEGORY=category)))))
    assert info.pkg_kind is kind
    assert info.category == category


def test_no_icon(tmp_path: Path) -> None:
    info = parse_pkg(write(tmp_path, build_pkg(PkgSpec.game(icon=None))))
    assert info.icon_png is None


def test_encrypted_icon_ignored(tmp_path: Path) -> None:
    spec = PkgSpec(entries=[PkgEntry(0x1000, build_sfo(default_sfo())), PkgEntry(0x1200, TINY_PNG, flags1=0x80000000)])
    assert parse_pkg(write(tmp_path, build_pkg(spec))).icon_png is None


def test_icon_not_png_ignored(tmp_path: Path) -> None:
    assert parse_pkg(write(tmp_path, build_pkg(PkgSpec.game(icon=b"not a png")))).icon_png is None


def test_other_entries_ignored(tmp_path: Path) -> None:
    spec = PkgSpec.game()
    spec.entries.insert(0, PkgEntry(0x0001, b"\x00" * 64, flags1=0x80000000))
    spec.entries.append(PkgEntry(0x0400, b"license", flags1=0x80000000))
    assert parse_pkg(write(tmp_path, build_pkg(spec))).title_id == "CUSA12345"


def test_title_id_falls_back_to_content_id(tmp_path: Path) -> None:
    sfo = default_sfo()
    del sfo["TITLE_ID"]
    del sfo["TITLE"]
    info = parse_pkg(write(tmp_path, build_pkg(PkgSpec.game(sfo))))
    assert info.title_id == "CUSA12345"
    assert info.title == "CUSA12345"  # title falls back to the id


def test_content_id_from_sfo_when_header_empty(tmp_path: Path) -> None:
    info = parse_pkg(write(tmp_path, build_pkg(PkgSpec.game(content_id=""))))
    assert info.content_id == "UP0000-CUSA12345_00-TESTGAME00000000"


def test_no_package_size_uses_region_bound(tmp_path: Path) -> None:
    data = build_pkg(PkgSpec.game(package_size=0))
    info = parse_pkg(write(tmp_path, data))
    assert info.declared_size == len(data)


def test_bigger_file_than_declared_is_ok(tmp_path: Path) -> None:
    data = build_pkg(PkgSpec.game()) + b"\x00" * 100
    info = parse_pkg(write(tmp_path, data))
    assert info.file_size == info.declared_size + 100


# ---------------------------------------------------------------- incomplete (still copying)


def test_truncated_body_is_incomplete(tmp_path: Path) -> None:
    data = build_pkg(PkgSpec.game())
    with pytest.raises(PkgIncompleteError, match="chép dở"):
        parse_pkg(write(tmp_path, data[:-1]))


def test_only_header_part_is_incomplete(tmp_path: Path) -> None:
    data = build_pkg(PkgSpec.game())
    with pytest.raises(PkgIncompleteError):
        parse_pkg(write(tmp_path, data[:0x100]))


def test_truncated_without_package_size_is_incomplete(tmp_path: Path) -> None:
    data = build_pkg(PkgSpec.game(package_size=0, pfs_size=0))
    # entries end exactly at EOF; cut into PARAM.SFO and zero the region bounds so only the entry table tells
    cut = bytearray(data[: 0x1000 + 2 * 32 + 10])
    struct.pack_into(">QQ", cut, 0x20, 0, 0)
    struct.pack_into(">QQ", cut, 0x410, 0, 0)
    with pytest.raises(PkgIncompleteError):
        parse_pkg(write(tmp_path, bytes(cut)))


def test_incomplete_is_a_parse_error() -> None:
    assert issubclass(PkgIncompleteError, PkgParseError)


# ---------------------------------------------------------------- invalid


def test_not_a_pkg(tmp_path: Path) -> None:
    with pytest.raises(PkgParseError, match="magic") as exc:
        parse_pkg(write(tmp_path, b"PK\x03\x04" + b"\x00" * 5000, "x.zip"))
    assert not isinstance(exc.value, PkgIncompleteError)


def test_ps5_pkg_has_clear_message(tmp_path: Path) -> None:
    with pytest.raises(PkgParseError, match="PS5") as exc:
        parse_pkg(write(tmp_path, b"\x7fFIH\x01\x00\x03\x00" + b"\x00" * 5000))
    assert not isinstance(exc.value, PkgIncompleteError)


def test_empty_file(tmp_path: Path) -> None:
    with pytest.raises(PkgParseError, match="magic"):
        parse_pkg(write(tmp_path, b""))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PkgParseError, match="Không mở được"):
        parse_pkg(tmp_path / "missing.pkg")


def test_missing_param_sfo(tmp_path: Path) -> None:
    spec = PkgSpec(entries=[PkgEntry(0x1200, TINY_PNG)])
    with pytest.raises(PkgParseError, match="PARAM.SFO"):
        parse_pkg(write(tmp_path, build_pkg(spec)))


def test_encrypted_param_sfo(tmp_path: Path) -> None:
    spec = PkgSpec(entries=[PkgEntry(0x1000, build_sfo(default_sfo()), flags1=0x80000000)])
    with pytest.raises(PkgParseError, match="mã hóa"):
        parse_pkg(write(tmp_path, build_pkg(spec)))


def test_corrupt_sfo(tmp_path: Path) -> None:
    spec = PkgSpec(entries=[PkgEntry(0x1000, b"garbage" * 10)])
    with pytest.raises(PkgParseError, match="magic"):
        parse_pkg(write(tmp_path, build_pkg(spec)))


def test_zero_entries(tmp_path: Path) -> None:
    with pytest.raises(PkgParseError, match="entry"):
        parse_pkg(write(tmp_path, build_pkg(PkgSpec(entries=[]))))


def test_absurd_entry_count(tmp_path: Path) -> None:
    data = bytearray(build_pkg(PkgSpec.game()))
    struct.pack_into(">I", data, 0x10, 0xFFFFFFFF)
    with pytest.raises(PkgParseError, match="bất thường"):
        parse_pkg(write(tmp_path, bytes(data)))


def test_entry_pointing_outside_complete_file_is_corrupt(tmp_path: Path) -> None:
    """File has its full declared size, but an entry points past EOF → corrupt, not 'still copying'."""
    data = bytearray(build_pkg(PkgSpec.game()))
    struct.pack_into(">I", data, 0x1000 + 0x10, len(data) + 1000)  # PARAM.SFO offset
    with pytest.raises(PkgParseError, match="hỏng") as exc:
        parse_pkg(write(tmp_path, bytes(data)))
    assert not isinstance(exc.value, PkgIncompleteError)


def test_no_title_id_anywhere(tmp_path: Path) -> None:
    sfo = default_sfo()
    del sfo["TITLE_ID"]
    del sfo["CONTENT_ID"]
    with pytest.raises(PkgParseError, match="Title ID"):
        parse_pkg(write(tmp_path, build_pkg(PkgSpec.game(sfo, content_id=""))))


# ---------------------------------------------------------------- large files / hashing


class _CountingFile:
    def __init__(self, f) -> None:
        self._f = f
        self.bytes_read = 0

    def read(self, n: int = -1) -> bytes:
        data = self._f.read(n)
        self.bytes_read += len(data)
        return data

    def __getattr__(self, name: str):
        return getattr(self._f, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self._f.close()


def test_large_file_reads_only_needed_regions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Parser must seek to the few regions it needs, never stream the game data (files can be 50 GB+)."""
    big = 64 * 1024 * 1024
    spec = PkgSpec.game(pfs_size=0)
    head = build_pkg(spec)
    spec.package_size = big
    p = write(tmp_path, build_pkg(spec))
    with p.open("r+b") as f:
        f.truncate(big)
    assert len(head) < 0x2000

    opened: list[_CountingFile] = []
    real_open = Path.open

    def counting_open(self: Path, *args, **kwargs):
        wrapper = _CountingFile(real_open(self, *args, **kwargs))
        opened.append(wrapper)
        return wrapper

    monkeypatch.setattr(Path, "open", counting_open)
    info = parse_pkg(p)
    assert info.file_size == big
    assert sum(w.bytes_read for w in opened) < 16 * 1024


def test_sha256_file(tmp_path: Path) -> None:
    data = b"abc" * 1000
    p = write(tmp_path, data)
    assert sha256_file(p, chunk_size=7) == hashlib.sha256(data).hexdigest()

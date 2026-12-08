from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools.send_to_ps5 import main, send_file


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    return tmp_path / "inbox"


def mk(tmp_path: Path, name: str, data: bytes = b"pkgdata") -> Path:
    d = tmp_path / "src"
    d.mkdir(exist_ok=True)
    p = d / name
    p.write_bytes(data)
    return p


def test_link_same_drive(tmp_path: Path, inbox: Path) -> None:
    src = mk(tmp_path, "game.pkg")
    msg = send_file(src, inbox)
    target = inbox / "game.pkg"
    assert target.read_bytes() == b"pkgdata"
    assert "liên kết" in msg
    assert os.path.samefile(src, target)
    assert not list(inbox.glob("*.part"))


def test_force_copy(tmp_path: Path, inbox: Path) -> None:
    src = mk(tmp_path, "game.pkg")
    assert "sao chép" in send_file(src, inbox, force_copy=True)
    assert not os.path.samefile(src, inbox / "game.pkg")


def test_already_there_skipped(tmp_path: Path, inbox: Path) -> None:
    src = mk(tmp_path, "game.pkg")
    send_file(src, inbox)
    assert "bỏ qua" in send_file(src, inbox)
    assert len(list(inbox.iterdir())) == 1


def test_name_clash_never_overwrites(tmp_path: Path, inbox: Path) -> None:
    inbox.mkdir()
    (inbox / "game.pkg").write_bytes(b"other content, different size")
    src = mk(tmp_path, "game.pkg")
    send_file(src, inbox)
    assert (inbox / "game.pkg").read_bytes() == b"other content, different size"
    assert (inbox / "game (2).pkg").read_bytes() == b"pkgdata"


def test_file_inside_inbox(tmp_path: Path, inbox: Path) -> None:
    inbox.mkdir()
    p = inbox / "game.pkg"
    p.write_bytes(b"x")
    assert "đã nằm trong inbox" in send_file(p, inbox)


@pytest.mark.parametrize("name", ["game.zip", "game.pkg.exe"])
def test_rejects_non_pkg(tmp_path: Path, inbox: Path, name: str) -> None:
    with pytest.raises(ValueError, match=".pkg"):
        send_file(mk(tmp_path, name), inbox)


def test_rejects_directory(tmp_path: Path, inbox: Path) -> None:
    d = tmp_path / "dir.pkg"
    d.mkdir()
    with pytest.raises(ValueError):
        send_file(d, inbox)


def test_main_with_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text('[ps5]\nip = "192.168.1.50"\n[ui]\nport = 18999\n', encoding="utf-8")
    shown: list[tuple[str, bool]] = []
    monkeypatch.setattr("tools.send_to_ps5.notify", lambda title, text, error=False: shown.append((text, error)))
    good = mk(tmp_path, "a.pkg")
    bad = mk(tmp_path, "b.txt")
    code = main([str(good), str(bad), "--config", str(cfg)])
    assert code == 1
    assert (tmp_path / "inbox" / "a.pkg").exists()
    text, error = shown[0]
    assert error and "✓ a.pkg" in text and "✗ b.txt" in text and "chưa chạy" in text


def test_main_bad_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tools.send_to_ps5.notify", lambda *a, **k: None)
    assert main([str(mk(tmp_path, "a.pkg")), "--config", str(tmp_path / "missing.toml")]) == 2

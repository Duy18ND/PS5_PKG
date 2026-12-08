from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ps5hub.pkg import debug_dump
from tests.pkgbuilder import TINY_PNG, PkgSpec, build_pkg, default_sfo

TOOL = Path(__file__).resolve().parent.parent / "tools" / "inspect_pkg.py"


def run_tool(*args: str) -> tuple[int, object]:
    proc = subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, timeout=60, encoding="utf-8"
    )
    return proc.returncode, json.loads(proc.stdout) if proc.stdout.strip() else proc.stderr


def test_debug_dump(tmp_path: Path) -> None:
    p = tmp_path / "g.pkg"
    data = build_pkg(PkgSpec.game())
    p.write_bytes(data)
    dump = debug_dump(p)
    assert dump["file_size"] == len(data)
    assert dump["header"]["package_size"] == len(data)
    assert [e["id"] for e in dump["entries"]] == ["0x1000", "0x1200"]
    assert dump["param_sfo"]["TITLE_ID"] == "CUSA12345"


def test_tool_single_file(tmp_path: Path) -> None:
    p = tmp_path / "g.pkg"
    p.write_bytes(build_pkg(PkgSpec.game()))
    icons = tmp_path / "icons"
    code, out = run_tool(str(p), "--icon-out", str(icons), "--sha256", "--raw")
    assert code == 0, out
    assert out["title"] == "Test Game ✓"
    assert out["pkg_kind"] == "base"
    assert out["system_ver"] == "0x05050000"
    assert out["size_matches_header"] is True
    assert len(out["sha256"]) == 64
    assert Path(out["icon_saved"]).read_bytes() == TINY_PNG
    assert out["raw"]["entries"][0]["id"] == "0x1000"


def test_tool_directory_with_bad_file(tmp_path: Path) -> None:
    (tmp_path / "a.pkg").write_bytes(build_pkg(PkgSpec.game(default_sfo(CATEGORY="gp"))))
    (tmp_path / "b.pkg").write_bytes(build_pkg(PkgSpec.game())[:-5])
    (tmp_path / "c.pkg").write_bytes(b"nope")
    code, out = run_tool(str(tmp_path))
    assert code == 1
    by_name = {Path(r["path"]).name: r for r in out}
    assert by_name["a.pkg"]["pkg_kind"] == "update"
    assert by_name["b.pkg"]["incomplete"] is True
    assert by_name["c.pkg"]["incomplete"] is False

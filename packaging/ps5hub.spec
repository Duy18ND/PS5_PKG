# PyInstaller spec: one windowed PS5PKGHub.exe (no console). Build with packaging\build_exe.bat.
# -*- mode: python ; coding: utf-8 -*-
import re
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent


def _build_version_info(root: Path) -> VSVersionInfo:
    meta = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version_str = str(meta["version"])
    parts = [int(p) for p in re.findall(r"\d+", version_str)[:4]]
    while len(parts) < 4:
        parts.append(0)
    ver_tuple = tuple(parts)
    ver_dotted = ".".join(str(n) for n in ver_tuple)
    return VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=ver_tuple,
            prodvers=ver_tuple,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "Duy18ND"),
                            StringStruct("FileDescription", "PS5 PKG Hub — LAN PS4 PKG Installer"),
                            StringStruct("FileVersion", ver_dotted),
                            StringStruct("InternalName", "PS5PKGHub"),
                            StringStruct("LegalCopyright", "Copyright (c) 2026 Duy18ND (MIT License)"),
                            StringStruct("OriginalFilename", "PS5PKGHub.exe"),
                            StringStruct("ProductName", "PS5 PKG Hub"),
                            StringStruct("ProductVersion", version_str),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )


a = Analysis(
    [str(ROOT / "packaging" / "desktop_entry.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "ps5hub" / "web" / "static"), "ps5hub/web/static"),
        (str(ROOT / "config.example.toml"), "."),
    ],
    # uvicorn picks its loop/protocol implementations by import string at runtime.
    hiddenimports=collect_submodules("uvicorn") + ["webview.platforms.edgechromium", "webview.platforms.winforms"],
    excludes=["tkinter", "pytest", "httpx", "_pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PS5PKGHub",
    icon=str(ROOT / "packaging" / "ps5hub.ico"),
    console=False,
    upx=False,
    version=_build_version_info(ROOT),
)

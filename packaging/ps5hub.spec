# PyInstaller spec: one windowed PS5PKGHub.exe (no console). Build with packaging\build_exe.bat.
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent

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
    version=None,
)

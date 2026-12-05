# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for building standalone pulse-web-monitor.exe on Windows."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("httpx") + collect_submodules("httpcore") + collect_submodules("anyio")

a = Analysis(
    ["pulse_monitor/__main__.py"],
    pathex=["."],
    binaries=[],
    datas=[("feeds.example.json", ".")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="pulse-web-monitor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
)

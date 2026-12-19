# PyInstaller spec for the Startup Finder desktop app. Build with packaging/build.ps1.
# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
ENGINES = [ROOT / "Apollo", ROOT / "wellfound"]
sys.path[:0] = [str(ROOT), *map(str, ENGINES)]

hiddenimports = [
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    *collect_submodules("apollo_tool"),
    *collect_submodules("startup_agent"),
    *collect_submodules("dns"),
]

# The Playwright driver (node + package) is needed; its browsers are not:
# the app drives the Edge or Chrome already installed on the laptop.
datas = [(str(ROOT / "app" / "ui"), "app/ui"), *collect_data_files("playwright")]

a = Analysis(
    [str(ROOT / "app" / "__main__.py")],
    pathex=[str(ROOT), *map(str, ENGINES)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="StartupFinder",
    icon=str(ROOT / "app" / "ui" / "icon.ico"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="StartupFinder", upx=False)

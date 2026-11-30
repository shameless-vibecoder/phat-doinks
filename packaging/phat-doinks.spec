# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Phat Doinks standalone binaries and AppImage."""

import importlib.util
import os
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"
ICON_PNG = SRC / "meme_sorter" / "assets" / "icon.png"

MODE = os.environ.get(
    "PHAT_DOINKS_MODE",
    "onefile" if sys.platform == "win32" else "onedir",
).lower()

datas = [
    (str(SRC / "meme_sorter" / "defaults"), "meme_sorter/defaults"),
    (str(SRC / "meme_sorter" / "assets"), "meme_sorter/assets"),
]
datas += collect_data_files("certifi")

hiddenimports = [
    "meme_sorter",
    "meme_sorter.classifier",
    "meme_sorter.cli",
    "meme_sorter.config",
    "meme_sorter.core",
    "meme_sorter.discovery",
    "meme_sorter.events",
    "meme_sorter.gui",
    "meme_sorter.launcher",
    "meme_sorter.media",
    "meme_sorter.metadata",
    "meme_sorter.models",
    "meme_sorter.prompt",
    "meme_sorter.state",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
]
hiddenimports += collect_submodules("rich._unicode_data")

if importlib.util.find_spec("anthropic") is not None:
    hiddenimports.append("anthropic")

# Exclude heavy unused Qt/stdlib modules to keep binary & AppImage size lean
excludes = [
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtNfc",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
    "tkinter",
    "unittest",
    "doctest",
]

a = Analysis(
    [str(SRC / "meme_sorter" / "launcher.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe_name = (
    "PhatDoinks-windows-x86_64"
    if sys.platform == "win32"
    else "phat-doinks"
)
is_console = sys.platform == "linux"
icon_arg = str(ICON_PNG) if ICON_PNG.exists() else None

if MODE == "onefile":
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=exe_name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=is_console,
        icon=icon_arg,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=exe_name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=is_console,
        icon=icon_arg,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name=exe_name,
    )
    if sys.platform == "darwin":
        app = BUNDLE(
            coll,
            name="Phat Doinks.app",
            icon=icon_arg,
            bundle_identifier="com.shamelessvibecoder.phatdoinks",
        )

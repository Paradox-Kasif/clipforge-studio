# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for ClipForge Studio standalone Windows desktop app."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
BACKEND = ROOT / "backend"
ICON_PATH = ROOT / "assets" / "clipforge.ico"

datas = []
binaries = []
hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "pydantic_settings",
    "multipart",
    "python_multipart",
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pystray._win32",
    "obsws_python",
    "pytchat",
    "websockets",
    "httpx",
    "google.genai",
    "google_auth_oauthlib",
    "googleapiclient",
    "googleapiclient.discovery",
    "googleapiclient.http",
    "boto3",
    "scipy.signal",
    "scipy.ndimage",
]

# Collect native libraries & data files required at runtime
for pkg in (
    "sounddevice",
    "_sounddevice_data",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "tokenizers",
    "rembg",
    "pooch",
    "yt_dlp",
    "pytchat",
    "google.genai",
    "certifi",
):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        pass

hiddenimports += collect_submodules("app")

a = Analysis(
    [str(BACKEND / "desktop_launcher.py")],
    pathex=[str(BACKEND)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "_pytest", "tkinter", "matplotlib"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ClipForgeStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ClipForgeStudio",
)

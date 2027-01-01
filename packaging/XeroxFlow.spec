# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIST = ROOT / "frontend" / "dist"
ICON_PATH = Path(SPECPATH) / "xeroxflow.ico"

datas = [
    (str(FRONTEND_DIST), "frontend/dist"),
]

datas += collect_data_files("reportlab")

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("websockets")
    + collect_submodules("reportlab.graphics.barcode")
    + collect_submodules("pystray")
    + [
        "multipart",
        "python_multipart",
        "anyio._backends._asyncio",
        "fitz",
        "pymupdf",
        "httpx",
        "PIL",
        "PIL.Image",
        "PIL.ImageDraw",
        "email.mime.multipart",
        "email.mime.text",
        "app",
        "app.main",
        "app.config",
        "app.database",
        "app.models",
        "app.auth",
        "app.bridge",
        "app.parser",
        "app.pdf_processor",
        "app.pricing",
        "app.printer",
        "app.relay_client",
        "app.retention",
        "app.security",
        "app.whatsapp",
        "app.workflow",
    ]
)

a = Analysis(
    [str(BACKEND_DIR / "desktop_launcher.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "scipy"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="XeroxFlow",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

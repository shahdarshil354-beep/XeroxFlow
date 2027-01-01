"""Configuration and directory paths for XeroxFlow (dev & frozen PyInstaller EXE safe)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))

if IS_FROZEN:
    # PyInstaller unpacks bundled read-only assets to sys._MEIPASS
    RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    BASE_DIR = Path(sys.executable).resolve().parent
    PROJECT_ROOT = BASE_DIR
    _DEFAULT_DATA_ROOT = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "XeroxFlow" / "data"
    FRONTEND_DIST_DIR = RESOURCE_ROOT / "frontend" / "dist"
    SAMPLES_DIR = RESOURCE_ROOT / "samples"
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    PROJECT_ROOT = BASE_DIR.parent
    RESOURCE_ROOT = PROJECT_ROOT
    _DEFAULT_DATA_ROOT = BASE_DIR / "data"
    FRONTEND_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"
    SAMPLES_DIR = BASE_DIR / "data" / "samples"

DATA_DIR = Path(os.getenv("XEROXFLOW_DATA_DIR", str(_DEFAULT_DATA_ROOT)))
UPLOAD_DIR = DATA_DIR / "uploads"
PREVIEW_DIR = DATA_DIR / "previews"
VIRTUAL_PRINT_DIR = DATA_DIR / "virtual_prints"
DB_PATH = Path(os.getenv("XEROXFLOW_DB_PATH", str(DATA_DIR / "xeroxflow.db")))

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt"}
MAX_UPLOAD_SIZE_BYTES = int(os.getenv("XEROXFLOW_MAX_UPLOAD_MB", "50")) * 1024 * 1024

DEFAULT_HOST = os.getenv("XEROXFLOW_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.getenv("XEROXFLOW_PORT", "8765"))

SESSION_TTL_HOURS = int(os.getenv("XEROXFLOW_SESSION_TTL_HOURS", "16"))

# Default owner credentials for first launch (shop owner is prompted to change in Settings)
DEFAULT_OWNER_USERNAME = os.getenv("XEROXFLOW_ADMIN_USER", "admin")
DEFAULT_OWNER_PASSWORD = os.getenv("XEROXFLOW_ADMIN_PASSWORD", "xerox123")


def ensure_directories() -> None:
    """Create all runtime directories if they do not exist."""
    for directory in (DATA_DIR, UPLOAD_DIR, PREVIEW_DIR, VIRTUAL_PRINT_DIR):
        directory.mkdir(parents=True, exist_ok=True)

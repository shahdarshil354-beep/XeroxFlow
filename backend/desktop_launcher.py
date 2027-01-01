"""Standalone Desktop Launcher for XeroxFlow (Windows single-EXE friendly).

Starts the FastAPI/Uvicorn backend in a background thread, opens the React dashboard
in a native app-mode window (Edge/Chrome --app, with browser fallback), and provides
a Windows System Tray icon for background operation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

# Ensure backend package is importable when running from source
if not getattr(sys, "frozen", False):
    _backend_dir = Path(__file__).resolve().parent
    if str(_backend_dir) not in sys.path:
        sys.path.insert(0, str(_backend_dir))

# Redirect stdout/stderr safely when built with PyInstaller --noconsole
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import uvicorn
from PIL import Image, ImageDraw

from app.config import DATA_DIR, DEFAULT_HOST, DEFAULT_PORT, ensure_directories
from app.main import app as fastapi_app

APP_URL = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}"
HEALTH_URL = f"{APP_URL}/api/health"


def _is_already_running() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1.2) as resp:
            return resp.status == 200
    except Exception:
        return False


def _wait_for_server(timeout_s: float = 20.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _is_already_running():
            return True
        time.sleep(0.25)
    return False


def _find_app_browser() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge.exe"),
        shutil.which("chrome.exe"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def _open_dashboard() -> None:
    """Open XeroxFlow in a dedicated chromeless app window (Edge/Chrome --app) or default browser."""
    browser = _find_app_browser()
    if browser:
        try:
            subprocess.Popen(
                [browser, f"--app={APP_URL}", "--window-size=1360,860"],
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            return
        except Exception:
            pass
    webbrowser.open(APP_URL)


def _open_data_folder() -> None:
    ensure_directories()
    if sys.platform == "win32":
        try:
            os.startfile(str(DATA_DIR))
        except Exception:
            pass


def _create_tray_image() -> Image.Image:
    """Draw a crisp 64x64 XeroxFlow printer tray icon."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([2, 2, 62, 62], radius=14, fill=(37, 99, 235, 255))
    # Printer top paper
    draw.rectangle([20, 12, 44, 26], fill=(255, 255, 255, 255))
    # Printer body
    draw.rounded_rectangle([12, 24, 52, 44], radius=5, fill=(255, 255, 255, 255))
    draw.ellipse([42, 29, 47, 34], fill=(16, 185, 129, 255))
    # Output sheet
    draw.rectangle([20, 38, 44, 53], fill=(224, 242, 254, 255), outline=(37, 99, 235, 255), width=2)
    return img


def main() -> None:
    ensure_directories()

    # Single-instance behavior: if XeroxFlow is already running, just open the UI and exit.
    if _is_already_running():
        _open_dashboard()
        return

    config = uvicorn.Config(
        fastapi_app,
        host=DEFAULT_HOST,
        port=DEFAULT_PORT,
        log_level="warning",
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, name="xeroxflow-server", daemon=True)
    server_thread.start()

    if _wait_for_server(timeout_s=20.0):
        _open_dashboard()

    # Run Windows System Tray icon (falls back gracefully if pystray unavailable)
    try:
        import pystray

        def _on_open(icon, item):
            _open_dashboard()

        def _on_data(icon, item):
            _open_data_folder()

        def _on_quit(icon, item):
            server.should_exit = True
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem("Open XeroxFlow Dashboard", _on_open, default=True),
            pystray.MenuItem("Open Shop Data Folder", _on_data),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit XeroxFlow", _on_quit),
        )
        tray = pystray.Icon("XeroxFlow", _create_tray_image(), "XeroxFlow — Running", menu)
        tray.run()
    except Exception:
        # Keep running even if tray icon isn't supported in headless session
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server.should_exit = True

    server.should_exit = True
    server_thread.join(timeout=3.0)


if __name__ == "__main__":
    main()

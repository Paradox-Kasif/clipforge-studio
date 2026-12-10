"""ClipForge Studio — Standalone Windows Desktop App Launcher.

Starts the embedded FastAPI + React studio server on 127.0.0.1:8000, opens a native
frameless desktop app window (Edge/Chrome App Mode with browser fallback), and stays
alive in the Windows System Tray so OBS, YouTube/Kick Chat, Hotkeys, and Voice Clipping
keep running smoothly while gaming.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

# Ensure backend package is importable when run from source too
_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from app.config import APP_ROOT, BUNDLE_ROOT, DATA_DIR, NO_WINDOW_FLAGS, ensure_data_dirs  # noqa: E402


_SUBPROCESS_PATCHED = False


def _patch_windows_subprocess_no_window() -> None:
    """Ensure NO child console tool (ffmpeg, ffprobe, yt-dlp, cloudflared) ever flashes a cmd window."""
    global _SUBPROCESS_PATCHED
    if _SUBPROCESS_PATCHED or sys.platform != "win32" or not NO_WINDOW_FLAGS:
        return
    _SUBPROCESS_PATCHED = True
    orig_init = subprocess.Popen.__init__
    skip_mask = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10) | getattr(
        subprocess, "DETACHED_PROCESS", 0x08
    )

    def _silent_popen_init(self, *args, **kwargs):
        flags = kwargs.get("creationflags", 0)
        if not (flags & skip_mask):
            kwargs["creationflags"] = flags | NO_WINDOW_FLAGS
        return orig_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _silent_popen_init  # type: ignore[method-assign]


def _setup_logging() -> Path:
    log_dir = DATA_DIR.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "clipforge.log"

    # Prevent PyInstaller --noconsole crashes where sys.stdout / sys.stderr are None
    if sys.stdout is None:
        sys.stdout = open(log_file, "a", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = open(log_file, "a", encoding="utf-8", buffering=1)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
        force=True,
    )
    return log_file


def _find_icon_path() -> Path | None:
    for candidate in (
        APP_ROOT / "assets" / "clipforge.ico",
        BUNDLE_ROOT / "assets" / "clipforge.ico",
        _THIS_DIR.parent / "assets" / "clipforge.ico",
    ):
        if candidate.exists():
            return candidate
    return None


def _is_server_healthy(url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _find_app_mode_browser() -> str | None:
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    for exe in ("msedge.exe", "chrome.exe"):
        found = shutil.which(exe)
        if found:
            return found
    return None


def open_app_window(url: str) -> None:
    """Launch ClipForge Studio in a clean frameless desktop app window (or browser fallback)."""
    browser = _find_app_mode_browser()
    if browser:
        try:
            subprocess.Popen(
                [
                    browser,
                    f"--app={url}",
                    "--window-size=1440,920",
                    "--new-window",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except Exception:
            pass
    webbrowser.open(url)


def open_data_folder() -> None:
    ensure_data_dirs()
    try:
        os.startfile(str(DATA_DIR))  # type: ignore[attr-defined]
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="ClipForge Studio Desktop App")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    args = parser.parse_args()

    _patch_windows_subprocess_no_window()
    ensure_data_dirs()
    _setup_logging()
    logger = logging.getLogger("clipforge.desktop")
    base_url = f"http://{args.host}:{args.port}"

    # Single-instance check: if already running, just open the desktop app window
    if _is_server_healthy(base_url, timeout=0.8):
        logger.info("ClipForge Studio is already running on %s — opening app window.", base_url)
        if not args.no_browser:
            open_app_window(base_url)
        return

    import uvicorn
    from app.main import app as fastapi_app

    config = uvicorn.Config(
        fastapi_app,
        host=args.host,
        port=args.port,
        log_config=None,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)

    server_thread = threading.Thread(target=server.run, daemon=True, name="clipforge-uvicorn")
    server_thread.start()

    # Wait up to 15s for local FastAPI server to be ready
    ready = False
    for _ in range(75):
        if _is_server_healthy(base_url, timeout=0.5):
            ready = True
            break
        if not server_thread.is_alive():
            break
        time.sleep(0.2)

    if not ready:
        logger.error("ClipForge Studio backend failed to start on %s", base_url)
        return

    logger.info("ClipForge Studio Desktop running at %s", base_url)
    if not args.no_browser:
        open_app_window(base_url)

    if args.no_tray:
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server.should_exit = True
            server_thread.join(timeout=5)
        return

    # Native Windows System Tray icon
    try:
        import pystray
        from PIL import Image

        icon_path = _find_icon_path()
        if icon_path and icon_path.exists():
            tray_img = Image.open(icon_path).convert("RGBA")
        else:
            tray_img = Image.new("RGBA", (64, 64), (214, 40, 57, 255))

        def _on_open(icon, item):
            open_app_window(base_url)

        def _on_browser(icon, item):
            webbrowser.open(base_url)

        def _on_data(icon, item):
            open_data_folder()

        def _on_quit(icon, item):
            logger.info("Shutting down ClipForge Studio from system tray...")
            server.should_exit = True
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem("Open ClipForge Studio", _on_open, default=True),
            pystray.MenuItem("Open in Web Browser", _on_browser),
            pystray.MenuItem("Open Data & Clips Folder", _on_data),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit ClipForge Studio", _on_quit),
        )
        tray = pystray.Icon("ClipForgeStudio", tray_img, "ClipForge Studio (Live)", menu)
        tray.run()
        server.should_exit = True
        server_thread.join(timeout=5)
    except Exception as exc:
        logger.warning("System tray unavailable (%s); staying alive until exit.", exc)
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server.should_exit = True
            server_thread.join(timeout=5)


if __name__ == "__main__":
    main()

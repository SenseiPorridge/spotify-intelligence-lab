"""One-click launcher used by the packaged Windows app (and `python -m sil.launcher`).

Starts the server, opens the browser, and puts a small icon in the system tray
(Open / Open data folder / Quit). Starting it twice just opens the browser again.
Optional settings (AI model, voice) live in a plain text file, see load_settings().
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "Spotify Intelligence Lab"
DEFAULT_PORT = 8765


def home_dir() -> Path:
    base = Path(os.environ.get("SIL_HOME", Path.home() / ".spotify-intelligence-lab"))
    base.mkdir(parents=True, exist_ok=True)
    return base


SETTINGS_TEMPLATE = """\
# Optional settings for Spotify Intelligence Lab. Lines starting with # are ignored.
# Remove the # at the start of a line to turn a setting on, then restart the app.
#
# Free on-device AI for the Ask box (needs Ollama from https://ollama.com):
# SIL_AI_MODEL=qwen3.5:4b
# SIL_AI_HOST=http://127.0.0.1:11434
#
# Voice questions use the browser's on-device speech recognition by default.
# Whisper on this PC is only available when running from source (see the README).
"""


def load_settings(path: Path | None = None) -> dict[str, str]:
    """Read KEY=VALUE lines from settings.env into os.environ (existing variables win)."""
    path = path or home_dir() / "settings.env"
    if not path.exists():
        try:
            path.write_text(SETTINGS_TEMPLATE, encoding="utf-8")
        except OSError:
            pass
        return {}
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k.startswith("SIL_") and v:
            found[k] = v
            os.environ.setdefault(k, v)
    return found


def bundled_dir() -> Path | None:
    """Folder holding the built frontend when running as a PyInstaller app."""
    root = getattr(sys, "_MEIPASS", None)
    return Path(root) / "frontend_dist" if root else None


def port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def is_our_app(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def pick_port(preferred: int = DEFAULT_PORT) -> int | None:
    """Preferred port if free, else the next free one. None if the app is already running."""
    if port_free(preferred):
        return preferred
    if is_our_app(preferred):
        return None
    for p in range(preferred + 1, preferred + 20):
        if port_free(p):
            return p
    return preferred


def wait_until_up(port: int, timeout: float = 60) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if is_our_app(port):
            return True
        time.sleep(0.3)
    return False


def _redirect_output_to_log() -> None:
    """A windowed app has no console, so send output to a log file instead."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = open(home_dir() / "app.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log


def _tray_icon_image():
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(29, 185, 84, 255))
    for i, h in enumerate((18, 34, 26, 40)):  # little equaliser bars
        x = 14 + i * 11
        d.rounded_rectangle((x, 50 - h, x + 7, 50), radius=3, fill=(10, 10, 10, 255))
    return img


def _message_box(text: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, APP_NAME, 0x40)
    except Exception:
        print(text)


def main() -> None:
    _redirect_output_to_log()
    load_settings()
    dist = bundled_dir()
    if dist and dist.exists():
        os.environ.setdefault("SIL_FRONTEND_DIST", str(dist))

    port = pick_port(int(os.environ.get("SIL_PORT", DEFAULT_PORT)))
    if port is None:  # already running: just show it
        webbrowser.open(f"http://127.0.0.1:{DEFAULT_PORT}")
        return
    url = f"http://127.0.0.1:{port}"

    import uvicorn
    from . import api  # imported after settings and SIL_FRONTEND_DIST are set

    server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    if not wait_until_up(port):
        _message_box(f"{APP_NAME} could not start. Details are in {home_dir() / 'app.log'}")
        return
    webbrowser.open(url)

    try:
        import pystray
        menu = pystray.Menu(
            pystray.MenuItem("Open", lambda: webbrowser.open(url), default=True),
            pystray.MenuItem("Open data folder", lambda: os.startfile(home_dir())),
            pystray.MenuItem("Open settings file", lambda: os.startfile(home_dir() / "settings.env")),
            pystray.MenuItem("Quit", lambda icon: (setattr(server, "should_exit", True), icon.stop())),
        )
        pystray.Icon("sil", _tray_icon_image(), APP_NAME, menu).run()
    except Exception as e:  # no tray available: stay up until the server stops
        print("Tray icon unavailable:", e)
        thread.join()
    server.should_exit = True
    thread.join(timeout=5)


if __name__ == "__main__":
    main()

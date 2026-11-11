"""
Desktop integration: one background server, a window and a tray icon.

    server   NiceGUI (headless), owns the tree connection, music, Teams, timers
    window   pywebview process showing the dashboard; closing it keeps the server
    tray     pystray process: open, favourite scenes, Teams, music, quit

The window and tray talk to the server over http://127.0.0.1:<port>/api/...
with a random per-run token in a header, so a web page in a browser cannot
drive the API (it cannot add custom headers to cross-origin requests).

Also: start at login (macOS LaunchAgent, Windows Run key, Linux autostart)
and finding an already running instance.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import secrets
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Optional

log = logging.getLogger("rctree.desktop")

TOKEN_HEADER = "X-RCTree-Token"
RUNTIME = Path.home() / ".rctree" / "runtime.json"     # port + token of the running server
APP_ID = "com.rctree.dashboard"


def self_cmd(*args: str) -> list[str]:
    """Command line that starts this app again (source or packaged)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "rctree_app", *args]


# ---- running instance ---------------------------------------------------------------------

def write_runtime(port: int, token: str) -> None:
    RUNTIME.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME.write_text(json.dumps({"port": port, "token": token, "pid": os.getpid()}))
    try:
        RUNTIME.chmod(0o600)
    except OSError:
        pass


def clear_runtime() -> None:
    try:
        if json.loads(RUNTIME.read_text()).get("pid") == os.getpid():
            RUNTIME.unlink()
    except (OSError, ValueError):
        pass


def api(path: str, port: Optional[int] = None, token: Optional[str] = None,
        timeout: float = 2.0) -> Optional[dict]:
    """Call the running server's API; None if it is not running."""
    if port is None or token is None:
        try:
            rt = json.loads(RUNTIME.read_text())
            port, token = rt["port"], rt["token"]
        except (OSError, ValueError, KeyError):
            return None
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{path}",
                                 headers={TOKEN_HEADER: token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except Exception:
        return None


def port_free(port: int, wait: float = 5.0) -> bool:
    """True once nothing listens on 127.0.0.1:port (waits up to `wait` s, e.g.
    for a previous instance that is still shutting down)."""
    import socket
    import time
    t0 = time.monotonic()
    while True:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # like uvicorn
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            if time.monotonic() - t0 > wait:
                return False
            time.sleep(0.3)
        finally:
            s.close()


def new_token() -> str:
    return secrets.token_urlsafe(24)


# ---- child processes -------------------------------------------------------------------------

class Children:
    """The window and tray processes of this server."""

    def __init__(self, port: int, token: str) -> None:
        self.port, self.token = port, token
        self.window: Optional[subprocess.Popen] = None
        self.tray: Optional[subprocess.Popen] = None

    def _env(self) -> dict:
        env = dict(os.environ)
        env["RCTREE_PORT"], env["RCTREE_TOKEN"] = str(self.port), self.token
        return env

    def window_open(self) -> bool:
        return self.window is not None and self.window.poll() is None

    def tray_running(self) -> bool:
        return self.tray is not None and self.tray.poll() is None

    def open_window(self) -> None:
        if self.window_open():
            return
        self.window = subprocess.Popen(self_cmd("--window"), env=self._env())

    def start_tray(self) -> bool:
        try:
            import pystray  # noqa: F401  (only check that it is importable here)
        except Exception as e:
            log.info("no tray icon: %s", e)
            return False
        self.tray = subprocess.Popen(self_cmd("--tray"), env=self._env())
        return True

    def stop(self) -> None:
        procs = [p for p in (self.window, self.tray) if p is not None and p.poll() is None]
        for p in procs:
            p.terminate()
        for p in procs:              # a Cocoa window process may ignore SIGTERM
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()


# ---- start at login ----------------------------------------------------------------------------

def _plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{APP_ID}.plist"


def _desktop_file() -> Path:
    return Path.home() / ".config" / "autostart" / "rctree.desktop"


def autostart_enabled() -> bool:
    system = platform.system()
    if system == "Darwin":
        return _plist().exists()
    if system == "Linux":
        return _desktop_file().exists()
    if system == "Windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, "RCTree")
                return True
        except OSError:
            return False
    return False


def set_autostart(on: bool) -> str:
    """Start the app in the background (tray only) at login. Returns a message."""
    cmd = self_cmd("--background")
    system = platform.system()
    try:
        if system == "Darwin":
            p = _plist()
            if on:
                import plistlib
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(plistlib.dumps({"Label": APP_ID, "ProgramArguments": cmd,
                                              "RunAtLoad": True, "ProcessType": "Interactive"}))
            elif p.exists():
                p.unlink()
        elif system == "Linux":
            p = _desktop_file()
            if on:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("[Desktop Entry]\nType=Application\nName=RCTree\n"
                             f"Exec={' '.join(_q(c) for c in cmd)}\nX-GNOME-Autostart-enabled=true\n")
            elif p.exists():
                p.unlink()
        elif system == "Windows":
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                                winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, "RCTree", 0, winreg.REG_SZ,
                                      subprocess.list2cmdline(cmd))
                else:
                    try:
                        winreg.DeleteValue(k, "RCTree")
                    except OSError:
                        pass
        else:
            return f"not supported on {system}"
    except OSError as e:
        return str(e)
    return "starts at login" if on else "does not start at login"


def _q(s: str) -> str:
    return f'"{s}"' if " " in s else s

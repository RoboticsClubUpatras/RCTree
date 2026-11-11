"""The dashboard window: a pywebview process pointed at the local server.

Closing it only closes the window; the server (and the tray) keep running.
The window closes itself when the server goes away (quit from the tray, or
a server that failed to start).
"""

from __future__ import annotations

import os
import threading
import time


def _server_up(url: str) -> bool:
    """The server listens (a page error must not keep the window from opening)."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    try:
        with socket.create_connection((u.hostname, u.port), timeout=1.5):
            return True
    except OSError:
        return False


def main() -> None:
    import webview

    port = int(os.environ.get("RCTREE_PORT", "8765"))
    url = f"http://127.0.0.1:{port}/"
    for _ in range(40):                     # wait for the server (up to ~20 s)
        if _server_up(url):
            break
        time.sleep(0.5)
    else:
        return
    win = webview.create_window("RCTree", url, width=1520, height=960, min_size=(900, 600),
                                background_color="#05080d")

    def watch() -> None:
        misses = 0
        while True:
            time.sleep(2.0)
            misses = 0 if _server_up(url) else misses + 1
            if misses >= 3:
                win.destroy()
                return

    threading.Thread(target=watch, daemon=True).start()
    webview.start()


if __name__ == "__main__":
    main()

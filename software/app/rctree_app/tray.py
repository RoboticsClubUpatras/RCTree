"""
Menu bar / system tray icon (separate process, see desktop.py).

Open the dashboard, recall favourite scenes, Teams presence, music sync,
back to the tree's own effects, open-on-plug-in, start at login, quit.
"""

from __future__ import annotations

import os
import platform
import threading
import time

from .desktop import api
from .icon import tray_image

PORT = int(os.environ.get("RCTREE_PORT", "8765"))
TOKEN = os.environ.get("RCTREE_TOKEN", "")


def call(path: str):
    return api(path, PORT, TOKEN)


def main() -> None:
    import pystray
    from pystray import Menu, MenuItem as Item

    state: dict = {}

    def refresh() -> None:
        while True:
            st = call("state")
            if st is None:                    # server gone: quit with it
                icon.stop()
                return
            state.clear()
            state.update(st)
            icon.title = st.get("title", "RCTree")
            try:
                icon.update_menu()
            except Exception:
                pass
            time.sleep(2.0)

    def scene_items():
        scenes = [s for s in state.get("scenes", []) if s.get("fav")] or state.get("scenes", [])
        if not scenes:
            return [Item("No scenes yet", None, enabled=False)]
        return [Item(s["name"], (lambda sid: lambda: call(f"scene/{sid}"))(s["id"]))
                for s in scenes]

    menu = Menu(
        Item("Open RCTree", lambda: call("open"), default=True),
        Item(lambda _: state.get("title", "RCTree"), None, enabled=False),
        Menu.SEPARATOR,
        Item("Scenes", Menu(lambda: scene_items())),
        Item("Back to tree effects", lambda: call("resume")),
        Item("Teams presence light", lambda: call("teams/toggle"),
             checked=lambda _: bool(state.get("teams"))),
        Item("Music sync", lambda: call("music/toggle"),
             checked=lambda _: bool(state.get("music"))),
        Menu.SEPARATOR,
        Item("Open when a tree is plugged in", lambda: call("pref/open_on_plug"),
             checked=lambda _: bool(state.get("open_on_plug"))),
        Item("Start at login", lambda: call("pref/start_at_login"),
             checked=lambda _: bool(state.get("start_at_login"))),
        Menu.SEPARATOR,
        Item("Quit RCTree", lambda: (call("quit"), icon.stop())),
    )
    icon = pystray.Icon("RCTree", tray_image(), "RCTree", menu)

    def setup(ic) -> None:
        ic.visible = True
        if platform.system() == "Darwin":           # menu bar only, no Dock icon
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().setActivationPolicy_(1)
            except Exception:
                pass
        threading.Thread(target=refresh, daemon=True).start()

    icon.run(setup=setup)


if __name__ == "__main__":
    main()

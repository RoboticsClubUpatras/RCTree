"""
python -m rctree_app [--browser | --background] [--port N] [--host ADDR]

  (default)     dashboard window + menu bar / tray icon; closing the window
                keeps RCTree running in the tray (Teams, music, timers)
  --background  tray icon only (used when starting at login)
  --browser     in the web browser instead of a window, no tray icon
Internal: --window / --tray start the window or tray process of a running server.
"""

import argparse
import os
import sys


def main() -> None:
    # packaged app: helper processes (multiprocessing) re-run this executable
    import multiprocessing
    multiprocessing.freeze_support()

    ap = argparse.ArgumentParser(description="RCTree control app")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--browser", action="store_true", help="open in the web browser instead of a window")
    g.add_argument("--background", action="store_true", help="start in the tray only")
    g.add_argument("--window", action="store_true", help=argparse.SUPPRESS)
    g.add_argument("--tray", action="store_true", help=argparse.SUPPRESS)
    g.add_argument("--usb-reset", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-show", action="store_true", help="do not open a browser (with --browser)")
    ap.add_argument("--host", help="tree address for this run ('none' = offline preview)")
    a, _ = ap.parse_known_args()   # packaged apps may get extra OS arguments (e.g. -psn_...)

    if a.window:
        from .window import main as window_main
        window_main()
        sys.exit(0)
    if a.usb_reset:
        from .dfu import reset_tree_usb
        sys.exit(0 if reset_tree_usb() else 1)
    if a.tray:
        from .tray import main as tray_main
        tray_main()
        sys.exit(0)
    if a.host is not None:
        os.environ["RCTREE_HOST"] = "" if a.host == "none" else a.host

    from .main import run

    run(mode="browser" if a.browser else "background" if a.background else "desktop",
        port=a.port, show=not a.no_show)

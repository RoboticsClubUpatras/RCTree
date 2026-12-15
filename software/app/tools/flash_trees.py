#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Flash many trees over USB (DFU), one after another, no debugger needed.

    software/app/.venv/bin/python software/app/tools/flash_trees.py [firmware.bin] [--once]

Default firmware: software/firmware/build/zephyr/zephyr.bin (build it first).
Plug trees in with a data USB-C cable, one or several at a time: each tree is
asked to reboot into its ROM bootloader, flashed, verified, and checked to come
back with the new version. Trees that already run it are skipped. A saved
power-up scene (last flash page) is kept. Ctrl-C stops; --once exits after the
trees that are plugged in now.

Uses the desktop app's updater (rctree_app.dfu); on Windows the bootloader
needs the WinUSB driver (Zadig) once.
"""

import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from rctree_app import dfu, network  # noqa: E402

DEFAULT_BIN = HERE.parents[1] / "firmware" / "build" / "zephyr" / "zephyr.bin"


def ask(ip: str, cmd: dict, timeout: float = 1.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(json.dumps(cmd).encode(), (ip, 5577))
        return json.loads(s.recv(4000))
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def answering_trees() -> dict:
    """tree_id -> (ip, fw) for every tree whose USB link is up and answers."""
    out = {}
    for link in network.find_links():
        if link.tree_ip:
            info = ask(link.tree_ip, {"cmd": "info", "id": 1})
            if info and info.get("ok"):
                out[link.tree_id] = (link.tree_ip, info.get("fw", "?"))
    return out


def silent_trees() -> list:
    """Tree adapters that are present but do not answer (link not up yet)."""
    ids = []
    for link in network.find_links():
        if not link.tree_ip or not ask(link.tree_ip, {"cmd": "ping", "id": 1}, 0.5):
            ids.append(link.tree_id)
    return ids


def usb_reset() -> None:
    """Re-enumerate the trees' USB from a fresh process (as the app does when
    the host leaves a tree's link down after it boots)."""
    subprocess.run([sys.executable, "-m", "rctree_app", "--usb-reset"],
                   cwd=str(HERE.parent), timeout=20, capture_output=True)


def flash_one(tree_id: str, ip: str, image: Path, version: str) -> bool:
    print(f"  {tree_id}: switching to the bootloader", flush=True)
    ask(ip, {"cmd": "dfu", "id": 2})
    last = [None]

    def progress(stage: str, f: float) -> None:
        if stage != last[0]:
            last[0] = stage
            print(f"  {tree_id}: {stage}", flush=True)

    try:
        dfu.update(str(image), progress)
    except Exception as e:  # noqa: BLE001
        print(f"❌ {tree_id}: update failed: {e}", flush=True)
        return False
    for _ in range(20):                                    # back with the new firmware?
        info = ask(ip, {"cmd": "info", "id": 3})
        if info and info.get("tree_id") == tree_id:
            ok = not version or info.get("fw") == version
            print(f"{'✅' if ok else '❌'} {tree_id}: running {info.get('fw')}", flush=True)
            return ok
        time.sleep(2)
    print(f"❌ {tree_id}: did not come back after the update (replug it)", flush=True)
    return False


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    once = "--once" in sys.argv
    image = Path(args[0]) if args else DEFAULT_BIN
    if not image.is_file():
        sys.exit(f"firmware not found: {image} (build it: west build -d build app)")
    data = image.read_bytes()
    m = re.search(rb"v\d+\.\d+\.\d+[\w.\-]*", data)
    version = m.group(0).decode() if m else ""
    print(f"Firmware {image.name} ({len(data)} bytes, {version or 'version unknown'})")
    print("Plug in trees with a data USB-C cable. Ctrl-C to stop.\n", flush=True)

    done, silent_since = set(), {}
    busy_until = time.monotonic() + 15       # --once: give trees time to appear
    while True:
        trees = answering_trees()
        todo = {t: v for t, v in trees.items() if t not in done}
        for tree_id, (ip, fw) in todo.items():
            if version and fw == version:
                print(f"✅ {tree_id}: already runs {fw}", flush=True)
            else:
                print(f"→ {tree_id}: {fw} -> {version or image.name}", flush=True)
                if not flash_one(tree_id, ip, image, version):
                    continue                                  # retried while plugged in
            done.add(tree_id)
        # trees whose USB link stays down: re-enumerate them, like the app does
        now = time.monotonic()
        for tree_id in silent_trees():
            first = silent_since.setdefault(tree_id, now)
            if now - first > 10:
                print(f"  {tree_id}: link down, reconnecting its USB", flush=True)
                usb_reset()
                silent_since[tree_id] = now
                busy_until = now + 20                 # it re-enumerates meanwhile
        # unplugged trees may come back later (e.g. a second round)
        present = {link.tree_id for link in network.find_links()}
        done &= present | set(trees)
        if todo:
            busy_until = time.monotonic() + 5
        if once and not todo and not silent_trees() and time.monotonic() > busy_until:
            break
        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nstopped")

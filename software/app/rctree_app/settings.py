"""Persistent app settings (~/.rctree/settings.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PATH = Path.home() / ".rctree" / "settings.json"

DEFAULTS: dict[str, Any] = {
    "host": "auto",            # "auto": find trees by their USB link, else an address
    "tree": None,              # preferred tree id when several are connected
    "favorites": ["#ff0000", "#00ff00", "#ffb000", "#ffffff", "#ff6a1a", "#0040ff", "#c000ff", "#00e0c0"],
    "autobright": {"enabled": False, "min_pct": 8, "max_pct": 100, "lux_full": 600,
                   "self_k": None},
    "presence_colors": {
        "Available": "#00c800", "Busy": "#ff0000", "InAMeeting": "#ff0000",
        "OnThePhone": "#ff0000", "Presenting": "#ff0050", "DoNotDisturb": "#a00000",
        "BeRightBack": "#ffb000", "Away": "#ffb000", "Offline": "#000000",
        "PresenceUnknown": "#202020",
    },
    "music": {"device": None, "effect": "spectrum", "gain": 1.0},
    "buzzer": {"volume": 100, "loudness": "loud"},
    "pomodoro": {"work_min": 25, "break_min": 5},
    # saved looks: {id, name, fav, kind: "effect"|"colours", effect, auto, speed,
    #               brightness (0..255), frame (hex per LED, kind "colours")}
    "scenes": [
        {"id": "s1", "name": "Classic", "fav": True, "kind": "effect", "effect": "cascade",
         "auto": False, "speed": 100, "brightness": 255},
        {"id": "s2", "name": "Calm", "fav": True, "kind": "effect", "effect": "breathe",
         "auto": False, "speed": 60, "brightness": 120},
        {"id": "s3", "name": "Party", "fav": True, "kind": "effect", "effect": "rainbow",
         "auto": False, "speed": 300, "brightness": 255},
    ],
    # tree id -> id of the scene saved on that tree for power-up (tells apart scenes
    # that differ only in brightness)
    "tree_scenes": {},
    "app": {"open_on_plug": True, "start_at_login": False},
    "scene": {
        "light_auto": True,     # studio light follows the tree's light sensor
        "light_level": 80,      # % when manual
        "light_min": 12,        # % auto range: dark room ..
        "light_max": 100,       # .. bright room
        "light_lux_full": 400,  # lx at which the auto studio reaches light_max
        "glow": 100,            # % LED glow strength
        "glow_size": 100,       # % LED glow size
        "dim_visibility": 45,   # % colour shown even for dim LEDs (0 = true to brightness)
        "view": "iso",          # camera preset on start
        "turntable": 0,         # deg/s, 0 = off
    },
}


class Settings:
    def __init__(self) -> None:
        self.data: dict[str, Any] = json.loads(json.dumps(DEFAULTS))
        try:
            saved = json.loads(PATH.read_text())
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(self.data.get(k), dict):
                    self.data[k].update(v)
                else:
                    self.data[k] = v
        except (OSError, ValueError):
            pass
        if self.data.get("host") == "192.168.7.1":     # pre per-tree-subnet default
            self.data["host"] = "auto"

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.data[key] = value
        self.save()

    def save(self) -> None:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(self.data, indent=1))

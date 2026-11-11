"""LED geometry of the digital twin (built by tools/build_twin.py)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"


@dataclass(frozen=True)
class Led:
    index: int
    name: str
    controller: int
    pos: tuple[float, float, float]     # scene mm: +Z up, front faces -Y
    normal: tuple[float, float, float]
    tier: int                           # 0 = top
    blade: int
    azimuth: int                        # deg, direction the LED lights

    @property
    def height(self) -> float:          # 0 (bottom) .. 1 (top)
        return min(1.0, max(0.0, self.pos[2] / 92.4))

    @property
    def board(self) -> str:
        return self.name.split("_")[0].lower()


def load() -> list[Led]:
    d = json.loads((ASSETS / "twin_leds.json").read_text())
    return [Led(l["index"], l["name"], l["controller"], tuple(l["pos"]), tuple(l["normal"]),
                l["tier"], l["blade"], l["azimuth"]) for l in d["leds"]]


LEDS = load()
N = len(LEDS)
TIERS = max(l.tier for l in LEDS) + 1


def angle_dist(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> tuple[int, int, int]:
    """h in [0,1) -> (r,g,b) 0..255"""
    i = int(h * 6) % 6
    f = h * 6 - math.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    r, g, b = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]
    return int(r * 255), int(g * 255), int(b * 255)


def scale(c: tuple[int, int, int], k: float) -> tuple[int, int, int]:
    k = max(0.0, min(1.0, k))
    return int(c[0] * k), int(c[1] * k), int(c[2] * k)

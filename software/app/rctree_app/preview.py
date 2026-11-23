"""
Offline preview: the tree's own effects computed in Python, so the 3D twin
animates (and the effect buttons work) with no tree connected.

Each effect is a port of the firmware's software/firmware/app/src/effects
with the same 8-bit maths, palettes and timings, driven by the same speed
setting. Keep them in step when an effect changes on the tree.
"""

from __future__ import annotations

import math
import random
import time

from .geometry import LEDS, N, TIERS

AUTOPLAY_S = 15.0
_zmin, _zmax = min(l.pos[2] for l in LEDS), max(l.pos[2] for l in LEDS)
H8 = [round((l.pos[2] - _zmin) / (_zmax - _zmin) * 255) for l in LEDS]   # height_u8
AZ8 = [(l.azimuth * 256 // 360) & 0xFF for l in LEDS]                    # fx_az8()

RED, GREEN, WHITE = (255, 0, 0), (0, 255, 0), (255, 255, 255)
GOLD, WARM_WHITE = (255, 120, 0), (255, 150, 60)


def scale8(a: int, s: int) -> int:
    return (a * (s + 1)) >> 8


def cscale(c, s: int):
    return tuple(scale8(v, s) for v in c)


def cadd(a, b):
    return tuple(min(255, x + y) for x, y in zip(a, b))


def blend(a, b, amount: int):
    inv = 255 - amount
    return tuple(scale8(x, inv) + scale8(y, amount) for x, y in zip(a, b))


def sin8(theta: int) -> int:
    return int((math.sin((theta & 0xFF) / 256 * 2 * math.pi) * 32767 + 32768)) >> 8


def angle_dist8(a: int, b: int) -> int:
    d = (a - b) & 0xFF
    return 256 - d if d > 128 else d


def hsv8(h: int, s: int, v: int):
    """led_hsv(): 6 regions of 43, all 0..255."""
    h &= 0xFF
    if s == 0:
        return (v, v, v)
    region = h // 43
    rem = ((h - region * 43) * 6) & 0xFF
    p = (v * (255 - s)) >> 8
    q = (v * (255 - ((s * rem) >> 8))) >> 8
    t = (v * (255 - ((s * (255 - rem)) >> 8))) >> 8
    return [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][min(region, 5)]


class Preview:
    EFFECTS = ["cascade", "rainbow", "spin", "twinkle", "candy", "breathe", "walk"]

    def __init__(self) -> None:
        self.effect = "candy"       # the tree's power-up state
        self.auto = False
        self.speed = 100           # % like the tree
        self.brightness = 255
        self._t_ms = 0.0
        self._last = time.monotonic()
        self._started = self._last
        self._tw_level = [0] * N
        self._tw_col = [(0, 0, 0)] * N
        self._tw_acc = 0

    def select(self, name: str) -> None:
        if name in self.EFFECTS and name != self.effect:
            self.effect = name
            self._t_ms = 0.0
            self._started = time.monotonic()

    def frame(self) -> list[tuple[int, int, int]]:
        now = time.monotonic()
        dt_real = min(0.2, now - self._last)
        self._last = now
        if self.auto and now - self._started >= AUTOPLAY_S:
            i = self.EFFECTS.index(self.effect)
            self.select(self.EFFECTS[(i + 1) % len(self.EFFECTS)])
        dt = dt_real * 1000 * self.speed / 100
        self._t_ms += dt
        return getattr(self, "_fx_" + self.effect)(int(self._t_ms), int(dt))

    # ---- ports of the firmware effects -------------------------------------------
    def _fx_cascade(self, t, dt):
        step, fade = 220, 700
        rnd = step * (TIERS + 2)
        pal = [RED, GREEN, GOLD, WARM_WHITE]
        r, in_round = t // rnd, t % rnd
        out = []
        for led in LEDS:
            since = in_round - led.tier * step
            col = pal[r % 4]
            if since < 0:
                since += rnd
                col = pal[(r + 3) % 4]
            lvl = 255 - since * 255 // fade if since < fade else 0
            out.append(cscale(col, lvl))
        return out

    def _fx_rainbow(self, t, dt):
        shift = (t // 12) & 0xFF
        return [hsv8(H8[i] + AZ8[i] // 4 - shift, 240, 255) for i in range(N)]

    def _fx_spin(self, t, dt):
        beam = (t % 1600) * 256 // 1600
        hue = (t // 60) & 0xFF
        out = []
        for i, led in enumerate(LEDS):
            d = angle_dist8(AZ8[i] + led.tier * 10, beam)
            lvl = 255 - d * 255 // 56 if d < 56 else 0
            lvl = scale8(lvl, lvl)
            out.append(cadd(hsv8(hue + H8[i] // 3, 255, lvl), (0, 6, 0)))
        return out

    def _fx_twinkle(self, t, dt):
        pal = [WARM_WHITE, GOLD, RED, WHITE, (80, 120, 255)]
        fade = dt * 500 * 16 // 1000
        self._tw_acc += dt * 9
        while self._tw_acc >= 1000:
            i = random.randrange(N)
            self._tw_acc -= 1000
            self._tw_level[i] = 255 << 4
            self._tw_col[i] = random.choice(pal)
        out = []
        for i in range(N):
            out.append(cadd((0, 28, 2), cscale(self._tw_col[i], self._tw_level[i] >> 4)))
            self._tw_level[i] = max(0, self._tw_level[i] - fade)
        return out

    def _fx_candy(self, t, dt):
        rot = (t % 6000) * 256 // 6000
        out = []
        for i in range(N):
            m = sin8(AZ8[i] + H8[i] - rot)
            out.append(blend(WHITE, RED, scale8(m, m)))
        return out

    def _fx_breathe(self, t, dt):
        n, base = t // 3000, (t % 3000) * 256 // 3000
        out = []
        for led in LEDS:
            red = ((led.azimuth // 90) + n) & 1
            v = sin8(base + led.tier * 24 - 64)
            out.append(cscale(RED if red else GREEN, scale8(v, v)))
        return out

    def _fx_walk(self, t, dt):
        on = (t // 120) % N
        return [WHITE if i == on else (0, 0, 0) for i in range(N)]

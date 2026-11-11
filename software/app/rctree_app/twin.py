"""
Interactive 3D digital twin of the tree.

- Board model (assets/tree.glb) built from the mechanical STEP assembly.
- Studio light rig whose level follows the room light the tree's VEML7700
  measures (dark room -> dim studio, LEDs glow; bright room -> bright studio),
  or a fixed level. All look settings live in settings["scene"].
- Every LED drawn at its lens position as an unlit core + additive glow in
  the colour the real LED shows (mirrored from the tree several times a second).
- Click an LED to select it (shift/ctrl/cmd-click adds to the selection).
"""

from __future__ import annotations

import math
import time
from typing import Callable, Optional

from nicegui import ui

from .client import hexcolor
from .geometry import ASSETS, LEDS, N
from .scene3d import LedObject, Studio

OFF_COLOR = "#a6a6a6"
GLOW_SIZE = 13.0          # mm, at 100 %     # a dark LED: light grey diffuse lens
VIEWS = {   # camera presets: the tree is 100 mm tall, centre at z ~ 48
    "front": dict(x=0, y=-125, z=64, look_at_x=0, look_at_y=0, look_at_z=46),
    "back": dict(x=0, y=125, z=64, look_at_x=0, look_at_y=0, look_at_z=46),
    "left": dict(x=-125, y=0, z=64, look_at_x=0, look_at_y=0, look_at_z=46),
    "right": dict(x=125, y=0, z=64, look_at_x=0, look_at_y=0, look_at_z=46),
    "top": dict(x=0, y=-1, z=160, look_at_x=0, look_at_y=0, look_at_z=46),
    "iso": dict(x=82, y=-98, z=86, look_at_x=0, look_at_y=0, look_at_z=46),
}


class Twin:
    def __init__(self, on_select: Callable[[list[int], bool], None], cfg: dict):
        self.on_select = on_select
        self.cfg = cfg                      # settings["scene"], edited by the Settings tab
        self.lux: Optional[float] = None
        self.selected: list[int] = []
        self._shown: list[Optional[tuple[str, float]]] = [None] * N
        self.scene: Optional[ui.scene] = None
        self.studio: Optional[Studio] = None
        self.level = cfg["light_level"] / 100 if not cfg["light_auto"] else 1.0
        self._sent = 0.0          # monotonic time the level was last sent to the browser

    def build(self) -> None:
        self.scene = ui.scene(width=800, height=600, grid=False, background_color="#d7dce3",
                              on_click=self._clicked, fps=30).classes("twin-scene")
        with self.scene:
            self.studio = Studio(self.level)
            # version query: the asset is served with a 1 h cache
            v = int((ASSETS / "tree.glb").stat().st_mtime)
            self.scene.gltf(f"/assets/tree.glb?v={v}")
            self.leds, self.rings = [], []
            for led in LEDS:
                x, y, z = led.pos
                nx, ny, nz = led.normal
                self.leds.append(LedObject(1.45, GLOW_SIZE * self.cfg["glow_size"] / 100).move(x + 0.3 * nx, y + 0.3 * ny, z)
                                 .material(OFF_COLOR, 0.0).with_name(f"led:{led.index}"))
                self.rings.append(self.scene.sphere(4.2, 14, 8, wireframe=True)
                                  .move(x, y, z).material("#0ea5e9", opacity=1.0).visible(False))
        self.view(self.cfg.get("view", "iso"), duration=0)
        ui.timer(1.0, self.apply_turntable, once=True)

    def view(self, name: str, duration: float = 0.6) -> None:
        if self.scene:
            self.scene.move_camera(**VIEWS.get(name, VIEWS["iso"]), duration=duration)

    # ---- look settings ------------------------------------------------------------------
    def apply_turntable(self) -> None:
        """Slow orbit around the tree (three.js OrbitControls autoRotate), deg/s."""
        if self.scene is None:
            return
        speed = float(self.cfg.get("turntable", 0))
        ui.run_javascript(
            f"const s = getElement({self.scene.id}); if (s && s.controls) {{"
            f"s.controls.autoRotate = {'true' if speed else 'false'};"
            f"s.controls.autoRotateSpeed = {speed / 12.0:.3f}; }}")   # 2.0 = 12 deg/s

    def apply_glow_size(self) -> None:
        size = GLOW_SIZE * self.cfg["glow_size"] / 100
        for led in getattr(self, "leds", []):
            led.set_glow_size(size)

    def apply_light(self) -> None:
        """Re-evaluate the studio level now (after a settings change)."""
        self.set_room_light(self.lux, force=True)

    # ---- studio light ---------------------------------------------------------------
    def set_room_light(self, lux: Optional[float], force: bool = False) -> None:
        """Studio level from the room light (lx, log scale) or the manual level."""
        if lux is not None:
            self.lux = lux
        if self.studio is None:
            return
        c = self.cfg
        if not c["light_auto"]:
            k = c["light_level"] / 100
        elif self.lux is None:
            return
        else:
            lo, hi = c["light_min"] / 100, c["light_max"] / 100
            full = max(5.0, float(c["light_lux_full"]))
            x = min(1.0, math.log10(1 + max(0.0, self.lux)) / math.log10(1 + full))
            k = lo + (hi - lo) * x
            if not force:
                k = self.level + 0.5 * (k - self.level)          # smooth sensor noise
        k = round(k, 3)
        # re-send now and then: a call made before the browser built the rig is lost
        if force or abs(k - self.level) > 0.015 or time.monotonic() - self._sent > 3.0:
            self.level = k
            self._sent = time.monotonic()
            self.studio.set_level(k)

    # ---- selection ---------------------------------------------------------------------
    def _clicked(self, e) -> None:
        idx = next((int(h.object_name.split(":")[1]) for h in e.hits
                    if h.object_name and h.object_name.startswith("led:")), None)
        if idx is None:
            return
        add = e.shift or e.ctrl or e.meta
        if add:
            if idx in self.selected:
                self.selected.remove(idx)
            else:
                self.selected.append(idx)
        else:
            self.selected = [idx]
        self._show_selection()
        self.on_select(list(self.selected), add)

    def select(self, indices: list[int]) -> None:
        self.selected = list(indices)
        self._show_selection()

    def _show_selection(self) -> None:
        for i, ring in enumerate(self.rings):
            ring.visible(i in self.selected)

    # ---- live colours -------------------------------------------------------------------
    def update(self, colors: list[tuple[int, int, int]], brightness: float = 1.0,
               online: bool = True) -> None:
        """colors: framebuffer (pixel order); brightness 0..1 as applied by the tree."""
        if self.scene is None:
            return
        floor = self.cfg["dim_visibility"] / 100
        gain = self.cfg["glow"] / 100
        for i, c in enumerate(colors[:N]):
            peak = max(c) / 255 * brightness
            if not online or peak < 0.015:
                hx, glow = OFF_COLOR, 0.0
            else:
                # show the hue at a visible level, glow scales with real intensity
                k = floor + (1 - floor) * brightness
                hx = hexcolor(tuple(min(255, int(v * k)) for v in c))
                glow = round(min(1.0, (0.25 + 0.9 * peak) * gain), 2)
            if self._shown[i] is None or self._shown[i][0] != hx or abs(self._shown[i][1] - glow) > 0.04:
                self._shown[i] = (hx, glow)
                self.leds[i].material(hx, glow)

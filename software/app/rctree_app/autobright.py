"""
Automatic brightness from the tree's VEML7700 ambient light sensor.

The sensor also sees the tree's own LEDs, so the measured lux is modelled
as  lux = ambient + k * led_current_mA.  k is measured once by a short
calibration (LEDs dark, then lit) and refined while running whenever the
LED current jumps. Ambient lux maps to brightness on a log scale between
the configured min and max, smoothed and slew-limited.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from typing import Optional

from .client import TreeClient
from .geometry import N
from .settings import Settings

log = logging.getLogger("rctree.autobright")


class AutoBrightness:
    def __init__(self, client: TreeClient, settings: Settings):
        self.client = client
        self.settings = settings
        self.ambient: Optional[float] = None
        self.target_pct: Optional[float] = None
        self.applied_pct: Optional[float] = None
        self.calibrating = False
        self.status = "off"
        self._prev: Optional[tuple[float, float]] = None   # (lux, mA)
        client.on_telemetry.append(self._on_telemetry)

    @property
    def cfg(self) -> dict:
        return self.settings["autobright"]

    @property
    def enabled(self) -> bool:
        return bool(self.cfg["enabled"])

    async def set_enabled(self, on: bool) -> None:
        self.cfg["enabled"] = on
        self.settings.save()
        if on and self.cfg.get("self_k") is None:
            await self.calibrate()
        self.status = "on" if on else "off"

    async def _wait_lux(self, settle: float) -> float:
        """Wait for a fresh sensor reading after `settle` s (sensor updates 1/s)."""
        await asyncio.sleep(settle)
        t0 = self.client.telemetry_time
        for _ in range(30):
            if self.client.telemetry_time > t0:
                break
            await asyncio.sleep(0.1)
        light = self.client.telemetry.get("light", {})
        return float(light.get("lux", 0.0))

    async def calibrate(self) -> Optional[float]:
        """~5 s: LEDs dark, then warm white; measures the LEDs' own contribution."""
        if not self.client.connected:
            return None
        self.calibrating = True
        self.status = "calibrating"
        try:
            dark = [(0, 0, 0)] * N
            lit = [(255, 200, 140)] * N
            stop = asyncio.Event()

            async def hold(frame):
                while not stop.is_set():
                    self.client.send_frame(frame)
                    await asyncio.sleep(0.1)

            task = asyncio.create_task(hold(dark))
            lux0 = await self._wait_lux(1.4)
            ma0 = float(self.client.telemetry["leds"]["current_ma"])
            task.cancel()
            stop.clear()
            task = asyncio.create_task(hold(lit))
            lux1 = await self._wait_lux(1.4)
            ma1 = float(self.client.telemetry["leds"]["current_ma"])
            stop.set()
            task.cancel()
            await self.client.try_cmd("resume")
            if ma1 - ma0 > 50:
                k = max(0.0, (lux1 - lux0) / (ma1 - ma0))
                self.cfg["self_k"] = round(k, 4)
                self.settings.save()
                log.info("self-illumination %.3f lx/mA (dark %.1f lx)", k, lux0)
                return k
            return None
        finally:
            self.calibrating = False
            self.status = "on" if self.enabled else "off"

    def _on_telemetry(self, t: dict) -> None:
        light, leds = t.get("light", {}), t.get("leds", {})
        if not light.get("ok") or self.calibrating:
            return
        lux, ma = float(light["lux"]), float(leds.get("current_ma", 0))
        k = self.cfg.get("self_k") or 0.0

        # refine k when the LED current jumps but the room presumably did not
        if self._prev is not None:
            dl, dm = lux - self._prev[0], ma - self._prev[1]
            if abs(dm) > 120:
                k_new = dl / dm
                if 0.0 <= k_new < 10.0:
                    k = 0.85 * k + 0.15 * k_new
                    self.cfg["self_k"] = round(k, 4)
        self._prev = (lux, ma)

        amb = max(0.0, lux - k * ma)
        self.ambient = amb if self.ambient is None else self.ambient + 0.25 * (amb - self.ambient)
        if not self.enabled:
            return

        lo, hi = float(self.cfg["min_pct"]), float(self.cfg["max_pct"])
        full = max(10.0, float(self.cfg["lux_full"]))
        x = math.log10(1 + self.ambient) / math.log10(1 + full)
        self.target_pct = lo + (hi - lo) * min(1.0, max(0.0, x))

        cur = self.applied_pct if self.applied_pct is not None else self.target_pct
        step = max(-4.0, min(4.0, self.target_pct - cur))    # <= 4 %/update (2 Hz)
        new = cur + step
        if self.applied_pct is None or abs(new - self.applied_pct) >= 1.0:
            self.applied_pct = new
            asyncio.ensure_future(self.client.try_cmd("brightness", value=round(new * 2.55)))

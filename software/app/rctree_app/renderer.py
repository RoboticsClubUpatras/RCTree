"""
App-side frame sources (music sync, office modes, timers, ...).

Exactly one source drives the LEDs at a time. While one is active, frames
are rendered at FPS and streamed to the tree with DDP (the tree pauses its
own effects). Stopping hands the LEDs straight back to the tree's effects.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Optional

from .client import TreeClient
from .geometry import N

log = logging.getLogger("rctree.renderer")

FPS = 40
Frame = list[tuple[int, int, int]]
Source = Callable[[float], Frame]     # t (s since start) -> colours


class Renderer:
    def __init__(self, client: TreeClient):
        self.client = client
        self.name: Optional[str] = None
        self._source: Optional[Source] = None
        self._task: Optional[asyncio.Task] = None
        self.last_frame: Frame = [(0, 0, 0)] * N
        self.on_change: list[Callable[[Optional[str]], None]] = []

    @property
    def active(self) -> bool:
        return self._source is not None

    def start(self, name: str, source: Source) -> None:
        self._source, self.name = source, name
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())
        self._notify()

    async def stop(self, name: Optional[str] = None) -> None:
        """Stop (only if `name` matches the running source, when given)."""
        if self._source is None or (name and name != self.name):
            return
        self._source, self.name = None, None
        if self._task:
            self._task.cancel()
            self._task = None
        await self.client.try_cmd("resume")
        self._notify()

    def _notify(self) -> None:
        for cb in self.on_change:
            cb(self.name)

    async def _loop(self) -> None:
        t0 = time.monotonic()
        period = 1.0 / FPS
        nxt = time.monotonic()
        while self._source is not None:
            try:
                frame = self._source(time.monotonic() - t0)
                if frame is not None:
                    self.last_frame = frame
                    if self.client.connected:
                        self.client.send_frame(frame)
            except Exception:
                log.exception("source %s failed", self.name)
            nxt += period
            await asyncio.sleep(max(0.0, nxt - time.monotonic()))

"""
Async client for the RCTree network protocol (see software/firmware/PROTOCOL.md).

- control/telemetry: JSON over UDP 5577, request ids, retries
- telemetry: subscription kept alive automatically, callbacks on every update
- connection: watched continuously, reconnects by itself (USB re-plug, reboot)
- pixels: DDP frames on UDP 4048
- audio: u8 8 kHz PCM on UDP 5578, paced by the tree's buffer reports
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import struct
import time
from typing import Any, Callable

log = logging.getLogger("rctree.client")

PORT_CTRL = 5577
PORT_DDP = 4048
PORT_AUDIO = 5578
PCM_RATE = 8000


class TreeError(Exception):
    pass


class _CtrlProtocol(asyncio.DatagramProtocol):
    def __init__(self, client: "TreeClient"):
        self.client = client

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            msg = json.loads(data)
        except ValueError:
            return
        self.client._on_message(msg)


class _AudioProtocol(asyncio.DatagramProtocol):
    def __init__(self, client: "TreeClient"):
        self.client = client

    def datagram_received(self, data: bytes, addr) -> None:
        if len(data) == 6 and data[0] == 0x70:
            buffered, free = struct.unpack(">HH", data[2:6])
            self.client.audio_buffered = buffered
            self.client.audio_last_reply = time.monotonic()


class TreeClient:
    def __init__(self, host: str = ""):
        self.host = host
        self.connected = False
        self.info: dict[str, Any] = {}
        self.telemetry: dict[str, Any] = {}
        self.telemetry_time = 0.0
        self.audio_buffered = 0
        self.audio_last_reply = 0.0
        self._ctrl: asyncio.DatagramTransport | None = None
        self._ddp: asyncio.DatagramTransport | None = None
        self._audio: asyncio.DatagramTransport | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 1
        self._ddp_seq = 0
        self._tasks: list[asyncio.Task] = []
        self.on_telemetry: list[Callable[[dict], Any]] = []
        self.on_connection: list[Callable[[bool], Any]] = []

    # ---- lifecycle ----------------------------------------------------------
    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._ctrl, _ = await loop.create_datagram_endpoint(lambda: _CtrlProtocol(self),
                                                            local_addr=("0.0.0.0", 0))
        self._ddp, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol,
                                                           local_addr=("0.0.0.0", 0))
        self._audio, _ = await loop.create_datagram_endpoint(lambda: _AudioProtocol(self),
                                                             local_addr=("0.0.0.0", 0))
        self._tasks.append(asyncio.create_task(self._watchdog()))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        if self.connected:
            try:
                await self.cmd("unsubscribe", retries=0, timeout=0.3)
            except TreeError:
                pass
        for tr in (self._ctrl, self._ddp, self._audio):
            if tr:
                tr.close()

    def set_host(self, host: str) -> None:
        if host != self.host:
            self.host = host
            self.info = {}
            self._set_connected(False)

    # ---- control ------------------------------------------------------------
    async def cmd(self, cmd: str, timeout: float = 0.6, retries: int = 2, **args) -> dict:
        if self._ctrl is None:
            raise TreeError("client not started")
        if not self.host:
            raise TreeError("no tree connected")
        req_id = self._next_id
        self._next_id += 1
        data = json.dumps(dict(cmd=cmd, id=req_id, **args), separators=(",", ":")).encode()
        for _ in range(retries + 1):
            fut = asyncio.get_running_loop().create_future()
            self._pending[req_id] = fut
            self._ctrl.sendto(data, (self.host, PORT_CTRL))
            try:
                return await asyncio.wait_for(fut, timeout)
            except asyncio.TimeoutError:
                continue
            finally:
                self._pending.pop(req_id, None)
        raise TreeError(f"no reply to '{cmd}' from {self.host}")

    async def check(self, cmd: str, **args) -> dict:
        rep = await self.cmd(cmd, **args)
        if not rep.get("ok"):
            raise TreeError(f"{cmd}: {rep.get('err')}")
        return rep

    async def try_cmd(self, cmd: str, **args) -> dict | None:
        """Fire-and-forget style helper for UI actions: logs instead of raising."""
        try:
            return await self.check(cmd, **args)
        except TreeError as e:
            log.warning("%s", e)
            return None

    def _on_message(self, msg: dict) -> None:
        fut = self._pending.get(msg.get("id"))
        if fut is not None and not fut.done():
            fut.set_result(msg)
            return
        if msg.get("t") == "telemetry":
            self.telemetry = msg
            self.telemetry_time = time.monotonic()
            for cb in list(self.on_telemetry):
                _call(cb, msg)

    def _set_connected(self, value: bool) -> None:
        if value != self.connected:
            self.connected = value
            log.info("tree %s %s", self.host, "connected" if value else "disconnected")
            for cb in list(self.on_connection):
                _call(cb, value)

    async def _watchdog(self) -> None:
        """Keep the connection and the telemetry subscription alive."""
        next_sub = 0.0
        while True:
            try:
                if not self.connected:
                    self.info = await self.check("info", retries=0, timeout=0.5)
                    next_sub = 0.0
                    self._set_connected(True)
                now = time.monotonic()
                if now >= next_sub:
                    await self.check("subscribe", period_ms=500)
                    next_sub = now + 20
                elif now - self.telemetry_time > 3.0:
                    await self.check("ping", retries=1, timeout=0.5)
                    next_sub = 0.0
            except TreeError:
                self._set_connected(False)
            await asyncio.sleep(1.0 if self.connected else 1.5)

    # ---- pixels (DDP) -------------------------------------------------------
    def send_frame(self, colors: list[tuple[int, int, int]]) -> None:
        """Send one full frame (list of (r, g, b) in pixel order) and show it."""
        if self._ddp is None or not self.host:
            return
        payload = bytes(v for c in colors for v in c)
        hdr = struct.pack(">BBBBIH", 0x41, self._ddp_seq & 0x0F, 0x0B, 1, 0, len(payload))
        self._ddp_seq += 1
        self._ddp.sendto(hdr + payload, (self.host, PORT_DDP))

    async def get_pixels(self) -> list[tuple[int, int, int]] | None:
        try:
            rep = await self.check("get_pixels", timeout=0.4, retries=0)
        except TreeError:
            return None
        h = rep.get("rgb", "")
        return [tuple(int(h[i + k:i + k + 2], 16) for k in (0, 2, 4)) for i in range(0, len(h), 6)]

    # ---- audio --------------------------------------------------------------
    def send_audio(self, samples: bytes, seq: int) -> None:
        if self._audio is not None and samples and self.host:
            self._audio.sendto(struct.pack(">BBH", 0x50, 1, seq & 0xFFFF) + samples,
                               (self.host, PORT_AUDIO))


def _call(cb: Callable, *args) -> None:
    try:
        r = cb(*args)
        if inspect.isawaitable(r):
            asyncio.ensure_future(r)
    except Exception:  # never let a UI callback kill the network loop
        log.exception("callback failed")


def hexcolor(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % tuple(rgb)


def parse_hex(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

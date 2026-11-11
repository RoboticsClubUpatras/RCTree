"""
Play any audio on the tree's buzzer.

Sources: audio/video files (any format ffmpeg reads), URLs (YouTube and
other sites via yt-dlp, or direct links), a microphone, or the computer's
system audio. Everything becomes 8 kHz unsigned 8-bit mono, band-limited
to what the buzzer can reproduce (~280-3600 Hz), compressed and limited
(a small transducer is loud only when the signal is dense: most of a song's
energy is bass it cannot play), then streamed to UDP 5578 paced by the
tree's buffer reports.

When playback stops the app sends stop_sound and the firmware drives the
buzzer output hard off (no PWM, no hum).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Optional

import numpy as np

from .client import PCM_RATE, TreeClient

log = logging.getLogger("rctree.buzzer")

CHUNK = 400               # samples per datagram (50 ms)
TARGET_BUFFER = 1600      # keep ~200 ms queued on the tree
_BAND = "highpass=f=280,lowpass=f=3600"
_NORM = "dynaudnorm=f=100:g=9:p=0.95:m=40"
_COMP = "acompressor=threshold=0.03:ratio=20:attack=1:release=30:makeup=20"
# RMS on a mastered pop track (-14 dBFS in): normal -15, loud -11, max -7 dBFS
LOUDNESS = {
    "normal": f"{_BAND},dynaudnorm=f=150:g=15:p=0.95:m=20,"
              "alimiter=limit=0.97:attack=2:release=40:level=false",
    "loud": f"{_BAND},{_NORM},acompressor=threshold=0.05:ratio=10:attack=1:release=40:makeup=12,"
            "alimiter=limit=0.97:attack=1:release=20:level=false",
    "max": f"{_BAND},{_NORM},{_COMP},volume=6dB,asoftclip=type=tanh,"
           "alimiter=limit=0.98:attack=1:release=10:level=false",
}
LIVE_DRIVE = {"normal": 1.0, "loud": 2.5, "max": 5.0}   # soft-clip drive for live input


def _ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def resolve_url(url: str) -> tuple[str, str]:
    """Return (media url, title) for a web page (YouTube etc.) or a direct link."""
    try:
        import yt_dlp
        with yt_dlp.YoutubeDL({"format": "bestaudio/best", "quiet": True,
                               "no_warnings": True, "noplaylist": True}) as ydl:
            info = ydl.extract_info(url, download=False)
            return info["url"], info.get("title") or url
    except Exception as e:
        log.info("yt-dlp could not resolve %s (%s), trying it as a direct link", url, e)
        return url, url


class BuzzerPlayer:
    def __init__(self, client: TreeClient):
        self.client = client
        self.label: Optional[str] = None
        self.error: Optional[str] = None
        self.progress: Optional[float] = None    # seconds played (files/urls)
        self._task: Optional[asyncio.Task] = None
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._live_stop = threading.Event()
        self._live_stream = None
        self._seq = 0
        self.loudness = "loud"

    @property
    def playing(self) -> bool:
        return self._task is not None and not self._task.done()

    # ---- control ----------------------------------------------------------------
    async def stop(self) -> None:
        self._live_stop.set()
        if self._live_stream is not None:
            try:
                self._live_stream.stop()
                self._live_stream.close()
            except Exception:
                pass
            self._live_stream = None
        if self._proc and self._proc.returncode is None:
            self._proc.kill()
        if self._task and not self._task.done():
            self._task.cancel()
        self._task, self.label, self.progress = None, None, None
        await self.client.try_cmd("stop_sound")

    async def play_file(self, path: str, label: Optional[str] = None) -> None:
        await self.stop()
        self.label, self.error = label or path, None
        self._task = asyncio.create_task(self._ffmpeg_stream(path))

    async def play_url(self, url: str) -> None:
        await self.stop()
        self.label, self.error = "resolving link...", None

        async def run():
            media, title = await asyncio.to_thread(resolve_url, url)
            self.label = title
            await self._ffmpeg_stream(media)

        self._task = asyncio.create_task(run())

    # ---- ffmpeg decode + paced streaming ------------------------------------------
    async def _ffmpeg_stream(self, src: str) -> None:
        cmd = [_ffmpeg(), "-nostdin", "-loglevel", "error", "-i", src, "-vn", "-ac", "1",
               "-ar", str(PCM_RATE), "-af", LOUDNESS.get(self.loudness, LOUDNESS["loud"]), "-f", "u8", "-"]
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            sent = 0
            t0 = time.monotonic()
            while True:
                data = await self._proc.stdout.read(CHUNK)
                if not data:
                    break
                # pace: stay ~TARGET_BUFFER ahead of real time, trust tree reports
                while True:
                    ahead = sent - (time.monotonic() - t0) * PCM_RATE
                    if ahead < TARGET_BUFFER and self.client.audio_buffered < 2 * TARGET_BUFFER:
                        break
                    await asyncio.sleep(0.02)
                self.client.send_audio(data, self._seq)
                self._seq += 1
                sent += len(data)
                self.progress = sent / PCM_RATE
            err = (await self._proc.stderr.read()).decode(errors="replace").strip()
            if err:
                self.error = err.splitlines()[-1]
            await asyncio.sleep(max(0.0, sent / PCM_RATE - (time.monotonic() - t0)) + 0.2)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.error = str(e)
            log.exception("playback failed")
        finally:
            self.label, self.progress = None, None

    # ---- live input (microphone or system audio) ------------------------------------
    async def play_live(self, source, label: str) -> None:
        """source: music.Source (sounddevice input or soundcard loopback)."""
        await self.stop()
        self.label, self.error = label, None
        self._live_stop.clear()
        loop = asyncio.get_running_loop()
        state = {"peak": 1e-3, "buf": np.zeros(0, np.float32), "seq": 0}

        def on_block(mono: np.ndarray, rate: int) -> None:
            # resample to 8 kHz (box filter + pick) and normalise
            step = rate / PCM_RATE
            x = np.concatenate([state["buf"], mono])
            n = int(len(x) // step)
            if n == 0:
                state["buf"] = x
                return
            idx = (np.arange(n) * step).astype(int)
            k = max(1, int(step))
            ker = np.ones(k) / k
            y = np.convolve(x, ker, mode="same")[idx]
            state["buf"] = x[int(n * step):]
            y = y - y.mean()
            state["peak"] = max(state["peak"] * 0.995, float(np.abs(y).max()))
            y = np.clip(y / (state["peak"] + 1e-6), -1, 1)
            y = np.where(np.abs(y) < 0.04, 0, y)            # noise gate -> silence
            d = LIVE_DRIVE.get(self.loudness, 2.5)          # soft-clip compression
            y = np.tanh(d * y) / np.tanh(d)
            pcm = (128 + 127 * y).astype(np.uint8).tobytes()
            if self.client.audio_buffered < 3 * TARGET_BUFFER:
                loop.call_soon_threadsafe(self.client.send_audio, pcm, state["seq"])
                state["seq"] += 1

        from .music import Capture
        cap = Capture(on_block)
        cap.start(source)

        async def wait():
            try:
                while not self._live_stop.is_set():
                    await asyncio.sleep(0.2)
            finally:
                cap.stop()
                self.label = None

        self._task = asyncio.create_task(wait())

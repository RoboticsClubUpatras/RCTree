"""
Music sync: LEDs follow whatever the computer is playing, from the audio
signal alone.

Capture (audio keeps playing on the speakers in every case, no extra drivers)
  macOS 14.2+    Core Audio process tap of the system output (macos_tap.py)
  Windows/Linux  system output via loopback (`soundcard` library)
  any OS         any input device (e.g. a microphone next to a speaker)

Analysis (numpy): 4 log-spaced bands with automatic gain, loudness, and a
spectral-flux onset detector for beats. Effects use the tree's 3D geometry.

LedFx (a full music-reactive LED application) was evaluated: it is a
standalone server with its own web UI and ~40 dependencies, so it is not
embedded. It can still drive the tree directly: add a DDP device at the
tree's address (10.77.N.1) with 28 pixels in LedFx.
"""

from __future__ import annotations

import logging
import math
import platform
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .geometry import LEDS, N, TIERS, angle_dist, hsv, scale

log = logging.getLogger("rctree.music")

BANDS = [(30, 150), (150, 500), (500, 2000), (2000, 9000)]   # bass .. highs
EFFECTS = ["spectrum", "pulse", "fountain", "spin", "sparkle"]
LOOPBACK_HINTS = ("blackhole", "loopback", "soundflower", "monitor", "stereo mix")


@dataclass
class Source:
    id: str
    label: str
    kind: str          # "sd" input | "sc" soundcard loopback | "tap" macOS process tap
    index: object = None


def list_sources() -> list[Source]:
    out: list[Source] = []
    from . import macos_tap
    if macos_tap.supported():
        out.append(Source("tap:system", "System audio (this Mac)", "tap"))
    if platform.system() != "Darwin":
        try:
            import soundcard as sc
            for m in sc.all_microphones(include_loopback=True):
                if m.isloopback:
                    out.append(Source(f"sc:{m.id}", f"System audio: {m.name}", "sc", m.id))
        except Exception as e:  # missing backend / no PulseAudio
            log.info("loopback capture unavailable: %s", e)
    try:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and not d["name"].startswith("RCTree"):
                tag = " (loopback)" if any(h in d["name"].lower() for h in LOOPBACK_HINTS) else ""
                out.append(Source(f"sd:{d['name']}", f"{d['name']}{tag}", "sd", i))
    except Exception as e:
        log.warning("no audio input devices: %s", e)
    # loopback-ish sources first
    out.sort(key=lambda s: not (s.kind in ("tap", "sc") or "loopback" in s.label))
    return out


class Capture:
    """Calls on_block(mono float32 array, samplerate) from a background thread."""

    def __init__(self, on_block):
        self._on_block = on_block
        self.started = 0.0        # monotonic start time
        self.last_signal = 0.0    # monotonic time of the last non-zero block
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._stream = None
        self._tap = None
        self.error: Optional[str] = None

    def on_block(self, mono: np.ndarray, rate: int) -> None:
        if mono.size and float(np.abs(mono).max()) > 1e-6:
            self.last_signal = time.monotonic()
        self._on_block(mono, rate)

    def silent_for(self) -> float:
        """Seconds without any signal since the start (a tap without permission
        delivers exact zeros)."""
        return time.monotonic() - max(self.started, self.last_signal)

    def start(self, src: Source, rate: int = 48000, block: int = 1024) -> None:
        self.stop()
        self._stop.clear()
        self.error = None
        self.started = time.monotonic()
        self.last_signal = 0.0
        if src.kind in ("sd", "tap"):
            import sounddevice as sd
            index = src.index
            if src.kind == "tap":
                from .macos_tap import SystemTap
                self._tap = SystemTap()
                index = self._tap.open()
            info = sd.query_devices(index)
            ch = min(2, int(info["max_input_channels"]))
            rate = int(info["default_samplerate"]) or rate

            def cb(data, frames, t, status):
                self.on_block(data.mean(axis=1).astype(np.float32), rate)

            self._stream = sd.InputStream(device=index, channels=ch, samplerate=rate,
                                          blocksize=block, dtype="float32", callback=cb)
            self._stream.start()
        else:
            self._thread = threading.Thread(target=self._sc_loop, args=(src, rate, block),
                                            daemon=True)
            self._thread.start()

    def _sc_loop(self, src: Source, rate: int, block: int) -> None:
        try:
            import soundcard as sc
            mic = sc.get_microphone(src.index, include_loopback=True)
            with mic.recorder(samplerate=rate, channels=2, blocksize=block) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=block)
                    self.on_block(data.mean(axis=1).astype(np.float32), rate)
        except Exception as e:
            self.error = str(e)
            log.warning("loopback capture failed: %s", e)

    def stop(self) -> None:
        self._stop.set()
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None
        if self._tap is not None:
            self._tap.close()
            self._tap = None


@dataclass
class Features:
    bands: list = field(default_factory=lambda: [0.0] * len(BANDS))  # 0..1, AGC'd
    level: float = 0.0           # 0..1 overall
    beat_time: float = 0.0       # monotonic time of last beat
    beats: int = 0
    centroid: float = 0.0        # 0..1 brightness of the sound


class Analyzer:
    def __init__(self) -> None:
        self.f = Features()
        self.gain = 1.0
        self._buf = np.zeros(2048, np.float32)
        self._peak = np.full(len(BANDS), 1e-3)
        self._lvl_peak = 1e-3
        self._prev_spec: Optional[np.ndarray] = None
        self._flux_hist: list[float] = []
        self._lock = threading.Lock()

    def feed(self, mono: np.ndarray, rate: int) -> None:
        n = len(mono)
        self._buf = np.concatenate([self._buf[n:], mono])[-2048:]
        x = self._buf * np.hanning(len(self._buf)) * self.gain
        spec = np.abs(np.fft.rfft(x))
        freqs = np.fft.rfftfreq(len(x), 1.0 / rate)

        e = np.array([spec[(freqs >= lo) & (freqs < hi)].mean() for lo, hi in BANDS])
        self._peak = np.maximum(self._peak * 0.997, e)          # slow AGC per band
        bands = np.clip(e / (self._peak + 1e-9), 0, 1) ** 1.4
        rms = float(np.sqrt(np.mean(mono ** 2))) * self.gain
        self._lvl_peak = max(self._lvl_peak * 0.998, rms)
        level = min(1.0, rms / (self._lvl_peak + 1e-9))
        silent = rms < 1e-4

        # onset: positive spectral flux in the low/mid range
        low = spec[(freqs > 30) & (freqs < 2000)]
        flux = 0.0 if self._prev_spec is None else float(np.maximum(low - self._prev_spec, 0).sum())
        self._prev_spec = low
        self._flux_hist = (self._flux_hist + [flux])[-43:]      # ~1 s
        mean, std = float(np.mean(self._flux_hist)), float(np.std(self._flux_hist))
        now = time.monotonic()
        beat = (not silent and flux > mean + 1.6 * std and flux > 1e-3
                and now - self.f.beat_time > 0.22)

        cen = float((spec * freqs).sum() / (spec.sum() + 1e-9)) / 6000.0
        with self._lock:
            k = 0.5
            self.f.bands = [0.0 if silent else (k * b + (1 - k) * o)
                            for b, o in zip(bands.tolist(), self.f.bands)]
            self.f.level = 0.0 if silent else 0.4 * level + 0.6 * self.f.level
            self.f.centroid = 0.8 * self.f.centroid + 0.2 * min(1.0, cen)
            if beat:
                self.f.beat_time = now
                self.f.beats += 1

    def snapshot(self) -> Features:
        with self._lock:
            return Features(list(self.f.bands), self.f.level, self.f.beat_time,
                            self.f.beats, self.f.centroid)


class MusicSync:
    def __init__(self) -> None:
        self.analyzer = Analyzer()
        self.capture = Capture(self.analyzer.feed)
        self.effect = "spectrum"
        self.source: Optional[Source] = None
        self.running = False
        self._hue = 0.0
        self._spin = 0.0
        self._last_beats = 0
        self._spark = [0.0] * N
        self._spark_col = [(255, 255, 255)] * N
        self._peak_h = 0.0

    def start(self, src: Source) -> None:
        self.capture.start(src)
        self.source, self.running = src, True

    def stop(self) -> None:
        self.capture.stop()
        self.running = False

    # ---- effects (called by the renderer at 40 fps) ----------------------------
    def frame(self, t: float) -> list[tuple[int, int, int]]:
        f = self.analyzer.snapshot()
        since_beat = time.monotonic() - f.beat_time
        new_beat = f.beats != self._last_beats
        self._last_beats = f.beats
        if new_beat:
            self._hue = (self._hue + 0.13 + random.random() * 0.1) % 1.0
        self._hue = (self._hue + 0.0008) % 1.0
        return getattr(self, "_fx_" + self.effect)(f, t, since_beat, new_beat)

    def _fx_spectrum(self, f, t, since_beat, new_beat):
        out = []
        for led in LEDS:
            band = len(BANDS) - 1 - min(led.tier, len(BANDS) - 1)       # top = highs
            v = f.bands[band]
            out.append(hsv((self._hue + band * 0.18) % 1.0, 1.0, v))
        return out

    def _fx_pulse(self, f, t, since_beat, new_beat):
        flash = math.exp(-since_beat * 5.0)
        base = hsv(self._hue, 1.0, 1.0)
        v = min(1.0, 0.15 * f.bands[0] + flash)
        return [scale(base, v)] * N

    def _fx_fountain(self, f, t, since_beat, new_beat):
        lvl = f.level ** 0.8
        self._peak_h = max(lvl, self._peak_h - 0.012)
        out = []
        for led in LEDS:
            h = led.height
            if h <= lvl:
                out.append(hsv(0.33 - 0.33 * h, 1.0, 1.0))           # green -> red
            elif abs(h - self._peak_h) < 0.12:
                out.append((255, 255, 255))
            else:
                out.append((0, 0, 0))
        return out

    def _fx_spin(self, f, t, since_beat, new_beat):
        self._spin = (self._spin + 2.0 + 14.0 * f.level + (90.0 if new_beat else 0.0)) % 360
        out = []
        for led in LEDS:
            d = angle_dist(led.azimuth + led.tier * 20, self._spin)
            v = max(0.0, 1.0 - d / 70.0) ** 2
            out.append(hsv((self._hue + led.height * 0.3) % 1.0, 1.0, max(v, 0.06 * f.level)))
        return out

    def _fx_sparkle(self, f, t, since_beat, new_beat):
        n_new = int(f.bands[3] * 3 + (4 if new_beat else 0))
        for _ in range(n_new):
            i = random.randrange(N)
            self._spark[i] = 1.0
            self._spark_col[i] = random.choice([(255, 255, 255), (255, 200, 80), (120, 160, 255)])
        out = []
        glow = f.bands[0] * 0.35
        for i, led in enumerate(LEDS):
            self._spark[i] *= 0.85
            base = (int(255 * glow), int(40 * glow), 0) if led.tier >= TIERS // 2 else (0, int(255 * glow), 0)
            s = scale(self._spark_col[i], self._spark[i])
            out.append(tuple(min(255, a + b) for a, b in zip(base, s)))
        return out

"""
Office tools that drive the tree from the app:

- Teams presence light: reads Microsoft Teams' local log (new Teams on
  macOS/Windows, classic Teams as fallback) - no account, API or admin
  consent needed. Colour per presence; unread notifications flash the tip.
- Busy light: set a status by hand.
- Pomodoro: the tree fills tier by tier during focus/break periods, buzzer
  chime at each change.
- Countdown timer, CPU load meter.
"""

from __future__ import annotations

import glob
import math
import os
import platform
import re
import time
from pathlib import Path
from typing import Callable, Optional

from .client import parse_hex
from .geometry import LEDS, N, hsv, scale

# ---- Teams presence --------------------------------------------------------------

NEW_TEAMS_RE = re.compile(r"availability: (\w+), unread notification count: (\d+)")
CLASSIC_RE = re.compile(r"StatusIndicatorStateService: Added (\w+)")


def teams_log_files() -> list[str]:
    home = Path.home()
    if platform.system() == "Darwin":
        pats = [home / "Library/Group Containers/UBF8T346G9.com.microsoft.teams/Library/"
                       "Application Support/Logs/MSTeams_*.log",
                home / "Library/Application Support/Microsoft/Teams/logs.txt"]
    elif platform.system() == "Windows":
        local = Path(os.environ.get("LOCALAPPDATA", home))
        roaming = Path(os.environ.get("APPDATA", home))
        pats = [local / "Packages/MSTeams_8wekyb3d8bbwe/LocalCache/Microsoft/MSTeams/Logs/MSTeams_*.log",
                roaming / "Microsoft/Teams/logs.txt"]
    else:
        pats = [home / ".config/Microsoft/Microsoft Teams/logs.txt"]
    files = []
    for p in pats:
        files += glob.glob(str(p))
    return sorted(files, key=os.path.getmtime)


# Presence of the strongest kind wins when several accounts are signed in
# (Teams logs one entry per account, without saying which is which): busy on
# any account means busy. "PresenceUnknown" (account not loaded) is ignored.
PRESENCE_RANK = {
    "Presenting": 10, "DoNotDisturb": 9, "Focusing": 9, "UrgentInterruptionsOnly": 9,
    "InAMeeting": 8, "InACall": 8, "OnThePhone": 8, "InAConferenceCall": 8,
    "Busy": 7, "BusyIdle": 6, "BeRightBack": 5, "Away": 4, "OutOfOffice": 4,
    "Available": 3, "AvailableIdle": 2, "Offline": 1,
}


# states without their own colour use the colour of a close relative
COLOR_ALIAS = {"AvailableIdle": "Available", "BusyIdle": "Busy", "InACall": "OnThePhone",
               "InAConferenceCall": "OnThePhone", "Focusing": "DoNotDisturb",
               "UrgentInterruptionsOnly": "DoNotDisturb", "OutOfOffice": "Away"}


def combine_presence(states: list[str]) -> Optional[str]:
    known = [s for s in states if s in PRESENCE_RANK]
    return max(known, key=PRESENCE_RANK.__getitem__) if known else None


class TeamsWatcher:
    """Follows Teams' local logs; call poll() periodically.

    New Teams starts a new log file every few minutes and logs presence only
    when it changes, so: on the first poll look back through the rotated logs
    for the last known state, then follow every file that grows (new files
    from their start). Each presence broadcast lists every signed-in account;
    they are combined with PRESENCE_RANK.
    """

    LOOKBACK_FILES = 80

    def __init__(self) -> None:
        self.presence: Optional[str] = None
        self.unread = 0
        self.unread_changed_at = 0.0
        self.log_file: Optional[str] = None
        self.accounts = 0
        self.states: list[str] = []          # per signed-in account, as Teams lists them
        self.account: Optional[int] = None   # follow one account (index) instead of all
        self._pos: dict[str, int] = {}
        self._started = False

    def _apply(self, line: str) -> bool:
        # only the global state lists every account in a fixed order; the
        # per-cloud "CloudStateChanged" lines list a subset and would mix them up
        found = NEW_TEAMS_RE.findall(line) if "GlobalState" in line else []
        if found:
            states = [a for a, _ in found]
            if self.account is not None and self.account < len(states) \
                    and states[self.account] in PRESENCE_RANK:
                state = states[self.account]
            else:
                state = combine_presence(states)
            unread = sum(int(u) for _, u in found)
            if any(x in PRESENCE_RANK for x in states):
                self.states = states
            if state is None:
                return False                     # accounts not loaded yet: keep the last state
            if unread > self.unread:
                self.unread_changed_at = time.monotonic()
            self.presence, self.unread, self.accounts = state, unread, len(found)
            return True
        m = CLASSIC_RE.search(line)
        if m:
            self.presence = m.group(1)
            return True
        return False

    @staticmethod
    def _read(path: str, start: int) -> tuple[list[str], int]:
        try:
            with open(path, "rb") as f:
                f.seek(start)
                data = f.read()
                return data.decode("utf-8", errors="replace").splitlines(), f.tell()
        except OSError:
            return [], start

    def poll(self) -> bool:
        """Returns True when presence or unread count changed."""
        files = teams_log_files()
        if not files:
            self.log_file = None
            return False
        before = (self.presence, self.unread)
        if not self._started:
            self._started = True
            for path in reversed(files[-self.LOOKBACK_FILES:]):   # newest first
                lines, end = self._read(path, 0)
                self._pos[path] = end
                if any(self._apply(line) for line in reversed(lines)):
                    break
            for path in files:                                   # follow from the ends
                if path not in self._pos:
                    self._pos[path] = os.path.getsize(path)
        else:
            for path in files[-3:]:                              # rotated files grow too
                lines, end = self._read(path, self._pos.get(path, 0))
                self._pos[path] = end
                for line in lines:
                    self._apply(line)
        self.log_file = files[-1]
        return (self.presence, self.unread) != before


# ---- frame sources ---------------------------------------------------------------

def solid(color: tuple[int, int, int]) -> list[tuple[int, int, int]]:
    return [color] * N


def breathing(color, t: float, period: float = 3.0, low: float = 0.35):
    k = low + (1 - low) * (0.5 + 0.5 * math.sin(2 * math.pi * t / period))
    return solid(scale(color, k))


def presence_frame(color_hex: str, presence: str, t: float, flash_since: Optional[float]):
    c = parse_hex(color_hex)
    if presence in ("DoNotDisturb", "Presenting"):
        frame = breathing(c, t, 2.0, 0.25)
    else:
        frame = solid(c)
    # new notification: the top tiers blink white for 4 s
    if flash_since is not None and time.monotonic() - flash_since < 4.0:
        on = int((time.monotonic() - flash_since) * 4) % 2 == 0
        for led in LEDS:
            if led.tier <= 1 and on:
                frame[led.index] = (255, 255, 255)
    return frame


def fill_frame(fraction: float, color, bg=(6, 6, 6)) -> list[tuple[int, int, int]]:
    """Fill the tree from the bottom up to `fraction` (0..1), soft edge."""
    out = []
    for led in LEDS:
        h = 1.0 - led.height              # 0 at the bottom
        k = max(0.0, min(1.0, (fraction - h) * 4 + 1)) if fraction > 0 else 0.0
        out.append(tuple(int(b + (c - b) * k) for c, b in zip(color, bg)))
    return out


class Pomodoro:
    def __init__(self, work_min: float, break_min: float, chime: Callable[[str], None]):
        self.work, self.brk = work_min * 60, break_min * 60
        self.chime = chime
        self.phase = "focus"
        self.started = time.monotonic()
        self.rounds = 0

    def remaining(self) -> float:
        total = self.work if self.phase == "focus" else self.brk
        return max(0.0, total - (time.monotonic() - self.started))

    def frame(self, t: float):
        total = self.work if self.phase == "focus" else self.brk
        done = (time.monotonic() - self.started) / total
        if done >= 1.0:
            self.phase = "break" if self.phase == "focus" else "focus"
            if self.phase == "focus":
                self.rounds += 1
            self.started = time.monotonic()
            self.chime(self.phase)
            done = 0.0
        color = (255, 40, 0) if self.phase == "focus" else (0, 200, 60)
        if self.phase == "focus" and total - (time.monotonic() - self.started) < 60:
            color = (255, 150, 0)               # last minute
        return fill_frame(1.0 - done, color)


class Countdown:
    def __init__(self, seconds: float, chime: Callable[[str], None]):
        self.total = seconds
        self.started = time.monotonic()
        self.chime = chime
        self.fired = False

    def remaining(self) -> float:
        return max(0.0, self.total - (time.monotonic() - self.started))

    def frame(self, t: float):
        rem = self.remaining()
        if rem <= 0:
            if not self.fired:
                self.fired = True
                self.chime("done")
            on = int(t * 3) % 2 == 0
            return solid((255, 0, 0) if on else (0, 0, 0))
        frac = rem / self.total
        color = hsv(0.33 * frac, 1.0, 1.0)      # green -> red as time runs out
        return fill_frame(frac, color)


def cpu_frame(load_pct: float, t: float):
    frac = max(0.02, load_pct / 100.0)
    color = hsv(0.33 * (1 - frac), 1.0, 1.0)
    return fill_frame(frac, color, bg=(0, 0, 10))

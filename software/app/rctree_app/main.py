"""
RCTree control app: 3D digital twin, LED control, sensors, music sync,
buzzer audio, office tools and firmware updates over the tree's USB link.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Optional

import psutil
from fastapi import HTTPException, Request
from nicegui import app, ui

from . import desktop, dfu, network
from .remote import Remote
from .autobright import AutoBrightness
from .buzzer_audio import BuzzerPlayer
from .client import TreeClient, TreeError, hexcolor, parse_hex
from .color_wheel import ColorWheel
from .geometry import ASSETS, LEDS, N
from .music import EFFECTS as MUSIC_EFFECTS, MusicSync, list_sources
from .office import COLOR_ALIAS, Countdown, Pomodoro, TeamsWatcher, cpu_frame, presence_frame, solid
from .preview import Preview
from .renderer import Renderer
from .settings import Settings
from .twin import VIEWS, Twin

log = logging.getLogger("rctree.app")

MELODIES = {
    "Jingle Bells": "659:250,659:250,659:500,659:250,659:250,659:500,659:250,784:250,523:250,"
                    "587:250,659:900",
    "We Wish You": "587:300,784:300,784:150,880:150,784:150,740:150,659:300,659:300,659:300,"
                   "880:300,880:150,988:150,880:150,784:150,740:300,587:300",
    "Silent Night": "784:600,880:200,784:400,659:1000,784:600,880:200,784:400,659:1000",
    "Doorbell": "1319:400,1047:700",
    "Beep": "2700:120,0:80,2700:120",
}
CHIMES = {"focus": "880:150,1175:300", "break": "1175:150,880:150,659:400",
          "done": "1568:150,0:80,1568:150,0:80,1568:400"}
FIRMWARE_BIN = Path(__file__).resolve().parents[2] / "firmware" / "build" / "zephyr" / "zephyr.bin"

# ---- app-wide state (one tree, one app) -----------------------------------------------

settings = Settings()
HOST_OVERRIDE = os.environ.get("RCTREE_HOST")            # --host: this run only, not saved
client = TreeClient(HOST_OVERRIDE if HOST_OVERRIDE is not None
                    else "" if settings["host"] == "auto" else settings["host"])
renderer = Renderer(client)
autob = AutoBrightness(client, settings)
music = MusicSync()
buzzer = BuzzerPlayer(client)
buzzer.loudness = settings["buzzer"].get("loudness", "loud")
teams = TeamsWatcher()
teams.account = settings.data.get("teams_account")
preview = Preview()          # the tree's effects, computed here when no tree is connected

state = {
    "pixels": [(0, 0, 0)] * N,         # latest LED colours (tree framebuffer or app frame)
    "manual": None,                    # frame being edited by hand (live control)
    "effects": [],
    "teams_on": False,
    "teams_flash": True,
    "pomodoro": None,
    "countdown": None,
    "cpu": 0.0,
    "busy": None,
    "trees": [],                       # connected tree links (network.Link)
    "speed": 100,                      # effect speed % last set from the app
    "can_save": False,                 # the tree's firmware has save/saved/forget
    "tree_saved": None,                # what the tree shows at power-up ("saved" reply)
}
history = {k: deque(maxlen=600) for k in ("t", "lux", "ma", "temp")}


def on_telemetry(t: dict) -> None:
    history["t"].append(time.strftime("%H:%M:%S"))
    history["lux"].append(t.get("light", {}).get("lux"))
    history["ma"].append(t.get("leds", {}).get("current_ma"))
    history["temp"].append(t.get("mcu", {}).get("temp_c"))


client.on_telemetry.append(on_telemetry)


async def on_connection(up: bool) -> None:
    if up:
        rep = await client.try_cmd("effects")
        if rep:
            state["effects"] = [e["name"] for e in rep["effects"] if not e.get("hidden")]
        await client.try_cmd("volume", value=settings["buzzer"]["volume"])
        await refresh_tree_saved()
    else:
        state["can_save"], state["tree_saved"] = False, None


async def refresh_tree_saved() -> None:
    """Ask the tree what it shows at power-up (older firmware: no 'saved' command)."""
    try:
        rep = await client.cmd("saved", retries=1)
    except TreeError:
        return
    state["can_save"] = bool(rep.get("ok"))
    state["tree_saved"] = rep if rep.get("ok") and rep.get("saved") else None


client.on_connection.append(on_connection)


async def pixel_mirror() -> None:
    """Keep state['pixels'] in sync with what the LEDs show."""
    while True:
        if renderer.active:
            state["pixels"] = renderer.last_frame
        elif client.connected:
            px = await client.get_pixels()
            if px and len(px) == N:
                state["pixels"] = px
        elif state["manual"] is not None:
            state["pixels"] = list(state["manual"])
        else:
            state["pixels"] = preview.frame()      # offline preview
        await asyncio.sleep(0.12 if client.connected else 0.05)


async def office_loop() -> None:
    while True:
        state["cpu"] = psutil.cpu_percent(interval=None)
        if state["teams_on"]:
            # in a thread: reading Teams' container can block on a macOS
            # "access data from other apps" prompt, which must not freeze the app
            await asyncio.to_thread(teams.poll)
        await asyncio.sleep(1.0)


async def chime(kind: str) -> None:
    await client.try_cmd("notes", seq=CHIMES[kind])


def pick_tree(tree_id: Optional[str]) -> None:
    """Switch to a connected tree (multi-tree: one is controlled at a time)."""
    link = next((t for t in state["trees"] if t.tree_id == tree_id), None)
    if link and link.tree_ip:
        settings["tree"] = tree_id
        client.set_host(link.tree_ip)


async def discovery_loop() -> None:
    """Follow trees being plugged in / out (host == "auto")."""
    while True:
        try:
            state["trees"] = await asyncio.to_thread(network.find_links)
        except Exception:
            log.exception("tree discovery failed")
        usable_now = [t for t in state["trees"] if t.tree_ip]
        if usable_now and not state.get("had_tree") and settings["app"]["open_on_plug"] \
                and run_cfg.get("children") is not None:
            run_cfg["children"].open_window()                  # a tree was plugged in
        state["had_tree"] = bool(usable_now)
        if settings["host"] == "auto" and HOST_OVERRIDE is None:
            usable = [t for t in state["trees"] if t.tree_ip]
            ips = [t.tree_ip for t in usable]
            if usable and client.host not in ips:
                pref = next((t for t in usable if t.tree_id == settings["tree"]), usable[0])
                log.info("tree %s found on %s (%s)", pref.tree_id, pref.iface, pref.tree_ip)
                client.set_host(pref.tree_ip)
            elif not usable and client.host:
                client.set_host("")
        await kick_silent_tree()
        await asyncio.sleep(5.0 if client.connected else 1.5)


async def kick_silent_tree() -> None:
    """The tree's USB network link intermittently fails to come up on the host
    after the tree boots (seen on macOS: the host waits at NCM data alternate 0).
    Re-enumerating the tree's USB from a helper process fixes it every time,
    so do that when a tree adapter is present but the tree stays silent."""
    now = time.monotonic()
    if client.connected or not state["trees"] or HOST_OVERRIDE is not None \
            or settings["host"] != "auto":
        state["silent_since"] = None
        return
    # restart the timer whenever the link makes progress (comes up, gets an address)
    sig = tuple((t.iface, t.host_ip) for t in state["trees"])
    if state.get("silent_since") is None or state.get("link_sig") != sig:
        state["silent_since"], state["link_sig"] = now, sig
        return
    has_ip = any(t.host_ip for t in state["trees"])
    if now - state["silent_since"] > (6 if has_ip else 12) and now - state.get("last_kick", 0.0) > 12:
        state["last_kick"] = state["silent_since"] = now
        log.info("tree adapter present but the tree is silent: re-enumerating its USB")
        import subprocess
        await asyncio.to_thread(subprocess.run, desktop.self_cmd("--usb-reset"),
                                timeout=15, capture_output=True)


@app.on_startup
async def _startup() -> None:
    await client.start()
    asyncio.create_task(discovery_loop())
    asyncio.create_task(pixel_mirror())
    asyncio.create_task(office_loop())
    if remote.cfg["enabled"]:
        remote.start()


@app.on_shutdown
async def _shutdown() -> None:
    if run_cfg.get("children") is not None:
        run_cfg["children"].stop()
    desktop.clear_runtime()
    remote.stop()
    music.stop()
    await buzzer.stop()
    await renderer.stop()
    await client.stop()


app.add_static_files("/assets", ASSETS)

# ---- local API for the window and tray processes (desktop.py) ------------------------------

run_cfg: dict = {"token": None, "children": None, "port": 8765, "mode": "desktop"}


def _check(request: Request) -> None:
    if not run_cfg["token"] or request.headers.get(desktop.TOKEN_HEADER) != run_cfg["token"]:
        raise HTTPException(status_code=403)


def _state() -> dict:
    name = client.info.get("name") if client.connected else None
    return {
        "title": f"{name} · {client.host}" if name else "RCTree · no tree connected",
        "connected": client.connected,
        "scenes": [{"id": s["id"], "name": s["name"], "fav": bool(s.get("fav"))}
                   for s in settings["scenes"]],
        "teams": state["teams_on"],
        "music": renderer.name == "music sync" and music.running,
        "open_on_plug": settings["app"]["open_on_plug"],
        "start_at_login": desktop.autostart_enabled(),
        "window": bool(run_cfg["children"] and run_cfg["children"].window_open()),
    }


@app.get("/api/state")
async def api_state(request: Request) -> dict:
    _check(request)
    return _state()


@app.get("/api/open")
async def api_open(request: Request) -> dict:
    _check(request)
    open_dashboard()
    return {"ok": True}


@app.get("/api/scene/{sid}")
async def api_scene(sid: str, request: Request) -> dict:
    _check(request)
    sc = scene_by_id(sid)
    if sc is None:
        raise HTTPException(status_code=404)
    await apply_scene(sc)
    return {"ok": True}


@app.get("/api/resume")
async def api_resume(request: Request) -> dict:
    _check(request)
    await music_stop_all()
    await set_teams(False)
    await back_to_effects()
    return {"ok": True}


@app.get("/api/teams/toggle")
async def api_teams(request: Request) -> dict:
    _check(request)
    await set_teams(not state["teams_on"])
    return _state()


@app.get("/api/music/toggle")
async def api_music(request: Request) -> dict:
    _check(request)
    if renderer.name == "music sync" and music.running:
        await stop_music()
        return _state()
    err = await start_music()
    return dict(_state(), error=err)


@app.get("/api/pref/{key}")
async def api_pref(key: str, request: Request) -> dict:
    _check(request)
    if key == "open_on_plug":
        settings["app"] = dict(settings["app"], open_on_plug=not settings["app"]["open_on_plug"])
    elif key == "start_at_login":
        desktop.set_autostart(not desktop.autostart_enabled())
    else:
        raise HTTPException(status_code=404)
    return _state()


@app.get("/api/quit")
async def api_quit(request: Request) -> dict:
    _check(request)
    asyncio.get_running_loop().call_later(0.2, app.shutdown)
    return {"ok": True}


def open_dashboard() -> None:
    """Show the dashboard: a window in desktop mode, else the web browser."""
    ch = run_cfg["children"]
    if ch is not None:
        ch.open_window()
    else:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{run_cfg['port']}/")


async def window_watch() -> None:
    """Without a tray icon, closing the last window quits the app."""
    ch = run_cfg["children"]
    seen = False
    while ch is not None:
        if ch.window_open():
            seen = True
        elif seen and not ch.tray_running():
            log.info("window closed and no tray icon: quitting")
            app.shutdown()
            return
        await asyncio.sleep(1.0)

# ---- LED writes ------------------------------------------------------------------------


async def take_over_manual() -> list:
    """Start hand-editing from what is currently shown."""
    if renderer.active:
        await renderer.stop()
    if state["manual"] is None:
        state["manual"] = list(state["pixels"])
    return state["manual"]


class Throttle:
    """Coalesce fast UI events (colour wheel drags) into <= 1 send per interval."""

    def __init__(self, interval: float = 0.06):
        self.interval, self._last, self._pending = interval, 0.0, None

    async def __call__(self, coro_fn) -> None:
        self._pending = coro_fn
        wait = self._last + self.interval - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
            if self._pending is not coro_fn:
                return
        self._last = time.monotonic()
        await coro_fn()


send_throttle = Throttle()


async def push_manual() -> None:
    frame = state["manual"]
    await client.try_cmd("pixels", start=0, rgb="".join(hexcolor(c)[1:] for c in frame))
    state["pixels"] = list(frame)


async def set_leds(indices: list[int], hex_color: str) -> None:
    frame = await take_over_manual()
    for i in indices:
        frame[i] = parse_hex(hex_color)
    await send_throttle(push_manual)


async def fill_all(hex_color: str) -> None:
    if renderer.active:
        await renderer.stop()
    state["manual"] = [parse_hex(hex_color)] * N
    await send_throttle(lambda: client.try_cmd("fill", rgb=hex_color[1:]))
    state["pixels"] = list(state["manual"])


async def back_to_effects() -> None:
    state["manual"] = None
    await renderer.stop()
    await client.try_cmd("resume")


async def run_effect(name: str) -> None:
    state["manual"] = None
    preview.select(name)
    await renderer.stop()
    if client.connected:
        await client.try_cmd("effect", name=name)


async def set_auto(on: bool) -> None:
    preview.auto = on
    if client.connected:
        await client.try_cmd("auto", on=on)


async def set_speed(pct: int) -> None:
    state["speed"] = preview.speed = pct
    if client.connected:
        await client.try_cmd("speed", percent=pct)


async def set_brightness(v255: int) -> None:
    preview.brightness = v255
    if client.connected:
        await client.try_cmd("brightness", value=v255)


# ---- scenes ------------------------------------------------------------------------------

def current_scene(name: str) -> dict:
    """Snapshot of what the tree shows now (effect + settings, or manual colours)."""
    live = client.telemetry.get("leds", {})
    sc = {"id": f"s{int(time.time() * 1000)}", "name": name or "Scene", "fav": False,
          "auto": live.get("auto", preview.auto) if client.connected else preview.auto,
          "speed": state["speed"],
          "brightness": live.get("brightness", preview.brightness) if client.connected
          else preview.brightness}
    if state["manual"] is not None:
        sc.update(kind="colours", frame=[hexcolor(c) for c in state["manual"]])
    else:
        eff = live.get("effect") if client.connected else preview.effect
        sc.update(kind="effect", effect=eff or preview.effect)
    return sc


async def apply_scene(sc: dict) -> None:
    await renderer.stop()
    await set_speed(int(sc.get("speed", 100)))
    if not autob.enabled:
        await set_brightness(int(sc.get("brightness", 255)))
    if sc.get("kind") == "colours" and sc.get("frame"):
        state["manual"] = [parse_hex(h) for h in sc["frame"]][:N]
        if client.connected:
            await push_manual()
    else:
        await run_effect(sc.get("effect", "rainbow"))
        await set_auto(bool(sc.get("auto", False)))
    state["scene"] = sc.get("id")


# ---- background features shared by the UI and the tray -------------------------------------

def teams_source(t: float):
    p = teams.presence or "PresenceUnknown"
    col = settings["presence_colors"].get(COLOR_ALIAS.get(p, p), "#202020")
    since = teams.unread_changed_at if state["teams_flash"] and teams.unread_changed_at else None
    return presence_frame(col, p, t, since)


async def set_teams(on: bool) -> None:
    state["teams_on"] = on
    if on:
        await asyncio.to_thread(teams.poll)      # may wait on a macOS permission prompt
        state["manual"] = None
        renderer.start("Teams status", teams_source)
    else:
        await renderer.stop("Teams status")


async def start_music(src=None) -> Optional[str]:
    """Start music sync with `src` or the saved source. Returns an error or None."""
    if src is None:
        sources = list_sources()
        src = next((s for s in sources if s.id == settings["music"]["device"]),
                   sources[0] if sources else None)
    if src is None:
        return "no audio source"
    music.analyzer.gain = settings["music"]["gain"]
    music.effect = settings["music"]["effect"]
    try:
        music.start(src)
    except Exception as e:
        return str(e)
    state["manual"] = None
    renderer.start("music sync", music.frame)
    return None


async def stop_music() -> None:
    music.stop()
    await renderer.stop("music sync")


# ---- power-up scene stored on the tree (firmware save / saved / forget) ---------------------

def _same_look(sc: dict, t: dict) -> bool:
    """Does scene `sc` show what the tree's saved record `t` shows (brightness aside)?"""
    if sc.get("kind") == "colours":
        frame = "".join(h.lstrip("#").lower() for h in sc.get("frame", []))
        return t.get("kind") == "colours" and t.get("rgb", "").lower() == frame
    return (t.get("kind") == "effect" and t.get("effect") == sc.get("effect")
            and int(t.get("speed", 0)) == int(sc.get("speed", 100))
            and bool(t.get("auto")) == bool(sc.get("auto", False)))


def _tree_key() -> str:
    return str(client.info.get("tree_id", ""))


def _remember_tree_scene(sid: Optional[str]) -> None:
    """Note which scene went on this tree (None: none of ours / the default)."""
    saved = dict(settings["tree_scenes"])
    if sid:
        saved[_tree_key()] = sid
    else:
        saved.pop(_tree_key(), None)
    settings["tree_scenes"] = saved


def on_tree(sc: dict) -> bool:
    """Is this scene the one the tree shows at power-up? The scene saved from here, as
    long as the tree still holds its look; else (saved from a phone, or before) the
    scene with the same look and brightness."""
    t = state["tree_saved"]
    if not t or not client.connected:
        return False
    sid = settings["tree_scenes"].get(_tree_key())
    mine = next((s for s in settings["scenes"] if s["id"] == sid), None)
    if mine is not None and _same_look(mine, t):
        return sc["id"] == sid
    return _same_look(sc, t) and int(t.get("brightness", -1)) == int(sc.get("brightness", 255))


def tree_saved_text() -> str:
    t = state["tree_saved"]
    if not t:
        return "the default (slow candy cane, 50 %)"
    what = (t["effect"].capitalize() + f" · speed {t.get('speed', 100)} %"
            + (" · auto" if t.get("auto") else "")) if t["kind"] == "effect" else "Manual colours"
    return f"{what} · {round(t.get('brightness', 255) / 2.55)} %"


async def save_to_tree(sc: Optional[dict] = None) -> Optional[str]:
    """Show `sc` (or keep the current look) and store it on the tree as its power-up
    scene. Returns an error message or None."""
    if not client.connected:
        return "No tree connected"
    if not state["can_save"]:
        return "This tree's firmware cannot save scenes: update it in Settings › Firmware"
    if sc is not None:
        await apply_scene(sc)
    elif renderer.active:
        return f"{renderer.name} runs on this computer and cannot be saved on the tree"
    try:
        rep = await client.check("save", timeout=1.5)
    except TreeError as e:
        return str(e).removeprefix("save: ").capitalize()
    state["tree_saved"] = rep
    _remember_tree_scene(sc["id"] if sc is not None else None)
    return None


async def forget_tree_scene() -> Optional[str]:
    """Back to the firmware's default power-up look."""
    if not client.connected:
        return "No tree connected"
    try:
        await client.check("forget", timeout=1.5)
    except TreeError as e:
        return str(e)
    state["tree_saved"] = None
    _remember_tree_scene(None)
    return None


def scene_by_id(sid: str) -> Optional[dict]:
    return next((s for s in settings["scenes"] if s["id"] == sid), None)


# ---- phone remote control (remote.py) -------------------------------------------------------

def remote_state() -> dict:
    live = client.telemetry.get("leds", {}) if client.connected else {}
    mode = renderer.name if renderer.active else "colours" if state["manual"] is not None else "effect"
    return {
        "connected": client.connected,
        "tree_name": client.info.get("name") if client.connected else None,
        "info": {k: client.info.get(k) for k in ("tree_id", "name", "fw", "leds")}
        if client.connected else {},
        "telemetry": client.telemetry if client.connected else {},
        "pixels": "".join(hexcolor(c)[1:] for c in state["pixels"]),
        "effects": state["effects"] or Preview.EFFECTS,
        "effect": live.get("effect", preview.effect),
        "auto": live.get("auto", preview.auto),
        "speed": state["speed"],
        "brightness": live.get("brightness", preview.brightness),
        "volume": settings["buzzer"]["volume"],
        "mode": mode,
        "scenes": [{"id": s["id"], "name": s["name"], "fav": bool(s.get("fav")),
                    "kind": s.get("kind"), "effect": s.get("effect"), "on_tree": on_tree(s)}
                   for s in settings["scenes"]],
        "can_save": state["can_save"],
        "tree_saved": tree_saved_text() if state["can_save"] else None,
        "tree_has_scene": state["tree_saved"] is not None,
        "teams": state["teams_on"],
        "presence": teams.presence,
        "music": renderer.name == "music sync" and music.running,
        "music_effect": settings["music"]["effect"],
        "music_effects": MUSIC_EFFECTS,
        "melodies": list(MELODIES),
    }


def _clamp(v, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(v)))


def _hex6(v) -> str:
    h = str(v).lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise ValueError("colour must be rrggbb")
    return h.lower()


async def remote_action(a: dict) -> dict:
    """One action from a paired phone; the same functions as the dashboard."""
    k, err = a.get("action"), None
    if k == "effect":
        await run_effect(str(a["name"]))
    elif k in ("next", "prev"):
        state["manual"] = None
        await renderer.stop()
        await client.try_cmd(k)
    elif k == "auto":
        await set_auto(bool(a["on"]))
    elif k == "speed":
        await set_speed(_clamp(a["percent"], 1, 1000))
    elif k == "brightness":
        await set_brightness(_clamp(a["value"], 0, 255))
    elif k == "fill":
        await fill_all("#" + _hex6(a["rgb"]))
    elif k == "leds":                       # whole frame "rrggbb" * N
        h = str(a["rgb"])
        frame = await take_over_manual()
        for i in range(min(N, len(h) // 6)):
            frame[i] = parse_hex(_hex6(h[6 * i:6 * i + 6]))
        await push_manual()
    elif k == "resume":
        await music_stop_all()
        await set_teams(False)
        await back_to_effects()
    elif k == "scene":
        sc = scene_by_id(str(a["id"]))
        if sc is None:
            raise KeyError("scene")
        await apply_scene(sc)
    elif k == "save_scene":
        settings["scenes"] = settings["scenes"] + [current_scene(str(a.get("name", "Scene"))[:40])]
    elif k == "save_to_tree":               # a scene by id, or the current look
        sc = scene_by_id(str(a["id"])) if a.get("id") else None
        if a.get("id") and sc is None:
            raise KeyError("scene")
        err = await save_to_tree(sc)
    elif k == "forget_tree":
        err = await forget_tree_scene()
    elif k == "teams":
        await set_teams(bool(a["on"]))
    elif k == "music":
        if a.get("effect") in MUSIC_EFFECTS:
            settings["music"] = dict(settings["music"], effect=a["effect"])
            music.effect = a["effect"]
        if a.get("on", True):
            if not (renderer.name == "music sync" and music.running):
                err = await start_music()
        else:
            await stop_music()
    elif k == "notes":
        seq = MELODIES.get(str(a.get("melody"))) or str(a.get("seq", ""))[:900]
        await client.try_cmd("notes", seq=seq)
    elif k == "tone":
        await client.try_cmd("tone", freq=_clamp(a.get("freq", 0), 0, 20000),
                             ms=_clamp(a.get("ms", 300), 0, 10000))
    elif k == "volume":
        v = _clamp(a["value"], 0, 100)
        settings["buzzer"] = dict(settings["buzzer"], volume=v)
        await client.try_cmd("volume", value=v)
    elif k == "stop_sound":
        await buzzer.stop()
        await client.try_cmd("stop_sound")
    elif k == "identify":
        await client.try_cmd("identify")
    elif k == "power_limit":
        await client.try_cmd("power_limit", ma=_clamp(a["ma"], 50, 1500))
    else:
        raise KeyError(k)
    return {"ok": err is None, "error": err, "state": remote_state()}


remote = Remote(settings, remote_state, remote_action)


# ---- UI ------------------------------------------------------------------------------

CSS = """
body { background: #05080d; }
.nicegui-content { padding: 0 !important; gap: 0 !important; }
.twin-scene { width: 100% !important; height: calc(100vh - 52px) !important; display: block; }
.card-dark { background: #0d1420 !important; border: 1px solid #1c2738; border-radius: 14px; }
.drawer-dark { background: #0a0f18 !important; }
.metric { font-size: 1.6rem; font-weight: 600; line-height: 1.1; }
.muted { color: #8b9bb4; }
.q-tab-panels { background: transparent !important; }
.swatch { width: 26px; height: 26px; border-radius: 50%; border: 2px solid #1e293b; cursor: pointer; }
"""


def card(title: Optional[str] = None):
    c = ui.card().classes("card-dark w-full")
    with c:
        if title:
            ui.label(title).classes("text-sm font-semibold uppercase tracking-wider muted")
    return c


def swatches(on_pick) -> None:
    with ui.row().classes("gap-2"):
        for h in settings["favorites"]:
            ui.element("div").classes("swatch").style(f"background:{h}").on(
                "click", lambda _, h=h: on_pick(h))


@ui.page("/")
def index() -> None:
    ui.dark_mode(True)
    ui.colors(primary="#22c55e", secondary="#0ea5e9", accent="#f59e0b", positive="#22c55e",
              negative="#ef4444", dark="#0d1420")
    ui.add_css(CSS)
    selection: list[int] = []

    # -------- left drawer: colour picker for clicked LEDs --------
    with ui.left_drawer(value=False, fixed=True).props("width=340 bordered").classes(
            "drawer-dark p-4") as led_drawer:
        led_title = ui.label().classes("text-lg font-semibold")
        led_info = ui.label().classes("muted text-sm")

        async def led_change(h: str) -> None:
            await set_leds(selection, h)

        led_wheel = ColorWheel(size=280, on_change=led_change, on_end=led_change)
        swatches(lambda h: (led_wheel.set_color(h), asyncio.ensure_future(led_change(h))))
        with ui.row().classes("w-full justify-between mt-2"):
            ui.button("Off", on_click=lambda: led_change("#000000")).props("flat color=grey")
            ui.button("Copy to all", on_click=lambda: fill_all(
                hexcolor(state["pixels"][selection[0]]) if selection else "#ffffff")).props("flat")
        with ui.row().classes("w-full justify-between"):
            ui.button("Back to effects", icon="auto_awesome", on_click=back_to_effects).props("flat")

            def close_picker() -> None:
                twin.select([])
                selection.clear()
                led_drawer.hide()

            ui.button("Done", on_click=close_picker)

    def on_select(indices: list[int], adding: bool) -> None:
        selection[:] = indices
        if not indices:
            led_drawer.hide()
            return
        first = LEDS[indices[0]]
        led_title.text = (f"LED {first.index}  ·  {first.name}" if len(indices) == 1
                          else f"{len(indices)} LEDs selected")
        faces = {(1, 0, 0): "+X", (-1, 0, 0): "-X", (0, -1, 0): "front", (0, 1, 0): "back"}
        led_info.text = (f"tier {first.tier} · {first.board} board · faces "
                         f"{faces.get(tuple(first.normal), '?')} · shift-click adds LEDs")
        led_wheel.set_color(hexcolor(state["pixels"][indices[0]]))
        led_drawer.show()

    twin = Twin(on_select, settings["scene"])

    # -------- right drawer: all controls --------
    with ui.right_drawer(value=False, fixed=True).props("width=640 bordered").classes(
            "drawer-dark") as ctrl_drawer:
        with ui.tabs().classes("w-full") as tabs:
            t_ctrl = ui.tab("Control", icon="palette")
            t_sens = ui.tab("Sensors", icon="sensors")
            t_music = ui.tab("Music", icon="graphic_eq")
            t_buzz = ui.tab("Buzzer", icon="volume_up")
            t_office = ui.tab("Office", icon="work")
            t_set = ui.tab("Settings", icon="settings")
        with ui.tab_panels(tabs, value=t_ctrl).classes("w-full"):
            with ui.tab_panel(t_ctrl):
                control_tab()
            with ui.tab_panel(t_sens):
                sensors_tab()
            with ui.tab_panel(t_music):
                music_tab()
            with ui.tab_panel(t_buzz):
                buzzer_tab()
            with ui.tab_panel(t_office):
                office_tab()
            with ui.tab_panel(t_set):
                settings_tab(twin)

    # -------- top bar --------
    with ui.header().classes("items-center justify-between py-1 px-3").style(
            "background: rgba(7,11,18,0.92); backdrop-filter: blur(8px); "
            "border-bottom: 1px solid #1c2738; height: 52px"):
        with ui.row().classes("items-center gap-3 no-wrap"):
            ui.label("🎄 RCTree").classes("text-lg font-bold")
            conn = ui.badge("searching…", color="orange")
            tree_sel = ui.select({}, on_change=lambda e: pick_tree(e.value) if e.value else None
                                 ).props("dense borderless options-dense dark").classes("text-sm")
            tree_sel.set_visibility(False)
            source = ui.badge("", color="purple")
            source_stop = ui.button(icon="stop", on_click=back_to_effects).props(
                "dense flat round size=sm").tooltip("back to the tree's own effects")
            quick = ui.label().classes("muted text-sm")
        with ui.row().classes("items-center gap-1 no-wrap"):
            for v in ("front", "right", "back", "left", "top", "iso"):
                ui.button(v, on_click=lambda v=v: twin.view(v)).props("flat dense size=sm color=grey-5")
            ui.button("all LEDs", icon="select_all",
                      on_click=lambda: (twin.select(list(range(N))), on_select(list(range(N)), True))
                      ).props("flat dense size=sm color=grey-5")
            with ui.button(icon="collections_bookmark").props("flat dense color=grey-5").tooltip(
                    "Scenes"):
                scenes_menu = ui.menu()

            def build_scenes_menu() -> None:
                scenes_menu.clear()
                with scenes_menu:
                    favs = [s for s in settings["scenes"] if s.get("fav")]
                    for sc in favs or settings["scenes"]:
                        ui.menu_item(("★ " if sc.get("fav") else "") + sc["name"],
                                     on_click=lambda sc=sc: apply_scene(sc))
                    if not settings["scenes"]:
                        ui.menu_item("No scenes yet (Control tab)").props("disable")

            scenes_menu.on("before-show", build_scenes_menu)
            build_scenes_menu()
            ui.button("Controls", icon="tune", on_click=ctrl_drawer.toggle).props("unelevated dense")

    # -------- the twin, full window --------
    twin.build()

    def refresh_header() -> None:
        if client.connected:
            name = client.info.get("name") or "tree"
            conn.text, conn.props["color"] = f"{name} · {client.host}", "green"
        elif HOST_OVERRIDE == "":
            conn.text, conn.props["color"] = "offline (--host none)", "grey"
        elif state["trees"]:
            conn.text, conn.props["color"] = "tree link found, connecting…", "orange"
        else:
            conn.text, conn.props["color"] = "plug in the tree", "red"
        conn.update()
        trees = {t.tree_id: f"RCTree {t.tree_id}" for t in state["trees"] if t.tree_ip}
        if len(trees) > 1:
            if tree_sel.options != trees:
                tree_sel.set_options(trees)
            cur = next((t.tree_id for t in state["trees"] if t.tree_ip == client.host), None)
            if tree_sel.value != cur:
                tree_sel.set_value(cur)
        tree_sel.set_visibility(len(trees) > 1)
        live = client.telemetry.get("leds", {})
        if renderer.active:
            src = renderer.name
        elif state["manual"] is not None or live.get("live") == "ctrl":
            src = "manual colours"
        elif live.get("live") == "ddp":
            src = "external DDP"
        else:
            src = None
        source.text = f"driving: {src}" if src else ""
        source.set_visibility(bool(src))
        source_stop.set_visibility(bool(src))
        t = client.telemetry
        if client.connected and t:
            quick.text = (f"{live.get('effect', '')} · {live.get('current_ma', 0)} mA · "
                          f"{t.get('mcu', {}).get('temp_c', '?')} °C · "
                          f"{t.get('light', {}).get('lux', '?')} lx")
        elif not client.connected:
            quick.text = f"offline preview · {preview.effect}" if state["manual"] is None \
                else "offline preview · manual colours"
        else:
            quick.text = ""

    def refresh_twin() -> None:
        t = client.telemetry
        b = t.get("leds", {}).get("brightness", 255) / 255
        if not client.connected:
            b = preview.brightness / 255
        twin.update(state["pixels"], b, True)
        room = autob.ambient if autob.ambient is not None else t.get("light", {}).get("lux")
        twin.set_room_light(room)

    ui.timer(0.12, refresh_twin)
    ui.timer(0.5, refresh_header)


# ---- tabs --------------------------------------------------------------------------------

def scenes_card() -> None:
    """Save the current look as a scene, recall it with one click, star favourites
    (favourites also appear in the top bar and the tray menu)."""
    with card("Scenes"):
        with ui.row().classes("items-center w-full no-wrap gap-2"):
            name = ui.input(placeholder="Name").props("dense").classes("grow")

            def save() -> None:
                sc = current_scene(name.value.strip())
                settings["scenes"] = list(settings["scenes"]) + [sc]
                name.value = ""
                build()
                ui.notify(f"Saved scene '{sc['name']}'", type="positive")

            ui.button("Save current", icon="add", on_click=save).props("dense unelevated")
        box = ui.column().classes("w-full gap-1")
        tree_box = ui.column().classes("w-full gap-0")

        async def to_tree(sc: dict) -> None:
            err = await save_to_tree(sc)
            if err:
                ui.notify(err, type="warning")
            else:
                ui.notify(f"'{sc['name']}' is now the tree's power-up scene", type="positive")
            build()

        async def forget() -> None:
            err = await forget_tree_scene()
            if err:
                ui.notify(err, type="warning")
            else:
                ui.notify("The tree starts with its default scene again", type="positive")
            build()

        def update(sid: str, **changes) -> None:
            settings["scenes"] = [dict(s, **changes) if s["id"] == sid else s
                                  for s in settings["scenes"]]
            build()

        def delete(sid: str) -> None:
            settings["scenes"] = [s for s in settings["scenes"] if s["id"] != sid]
            build()

        def build() -> None:
            box.clear()
            with box:
                if not settings["scenes"]:
                    ui.label("No scenes yet: set up a look and press Save current.").classes(
                        "muted text-sm")
                for sc in settings["scenes"]:
                    desc = (sc.get("effect", "").capitalize() if sc.get("kind") == "effect"
                            else "Manual colours")
                    desc += f" · {round(sc.get('brightness', 255) / 2.55)} %"
                    if sc.get("kind") == "effect":
                        desc += f" · speed {sc.get('speed', 100)} %"
                    with ui.row().classes("items-center w-full no-wrap gap-1"):
                        ui.button(icon="star" if sc.get("fav") else "star_border",
                                  on_click=lambda sc=sc: update(sc["id"], fav=not sc.get("fav"))
                                  ).props("flat round dense size=sm color=amber")
                        ui.button(sc["name"], on_click=lambda sc=sc: apply_scene(sc)).props(
                            "flat dense no-caps").classes("grow justify-start")
                        ui.label(desc).classes("muted text-xs")
                        if state["can_save"]:
                            here = on_tree(sc)
                            ui.button(icon="memory" if here else "file_download",
                                      on_click=lambda sc=sc: to_tree(sc)).props(
                                f"flat round dense size=sm color={'green' if here else 'grey'}"
                            ).tooltip("Shown by the tree at power-up" if here
                                      else "Save to tree: show this at power-up, without the app")
                        ui.button(icon="close", on_click=lambda sc=sc: delete(sc["id"])).props(
                            "flat round dense size=sm color=grey")
            tree_box.clear()
            if state["can_save"]:
                with tree_box, ui.row().classes("items-center w-full no-wrap gap-2 pt-2"):
                    ui.icon("memory", size="xs").classes("muted")
                    ui.label(f"At power-up: {tree_saved_text()}").classes("muted text-xs grow")
                    if state["tree_saved"]:
                        ui.button("Reset to default", on_click=forget).props(
                            "flat dense no-caps size=sm color=grey")

        # rebuild when the tree connects or its saved scene changes (also from a phone)
        shown = {"sig": None}

        def watch() -> None:
            sig = (client.connected, state["can_save"], repr(state["tree_saved"]))
            if sig != shown["sig"]:
                shown["sig"] = sig
                build()

        build()
        ui.timer(1.0, watch)


def control_tab() -> None:
    with ui.row().classes("w-full gap-4 items-start no-wrap"):
        with card("All LEDs").style("max-width:330px"):
            wheel = ColorWheel(size=250, on_change=fill_all, on_end=fill_all)
            swatches(lambda h: (wheel.set_color(h), asyncio.ensure_future(fill_all(h))))
            with ui.row():
                ui.button("All off", on_click=lambda: fill_all("#000000")).props("flat color=grey")
                ui.button("Back to effects", icon="auto_awesome", on_click=back_to_effects)

        with ui.column().classes("grow gap-4"):
            with card("Modes"):
                modes = ui.row().classes("gap-2 flex-wrap")

                def cur_effect() -> Optional[str]:
                    if client.connected:
                        return client.telemetry.get("leds", {}).get("effect")
                    return preview.effect

                def build_modes() -> None:
                    modes.clear()
                    cur = cur_effect()
                    names = state["effects"] if client.connected and state["effects"] \
                        else Preview.EFFECTS
                    with modes:
                        for name in names:
                            ui.button(name.capitalize(), on_click=lambda n=name: run_effect(n)
                                      ).props("unelevated" if name == cur else "outline")
                    modes.sig = (cur, tuple(names))

                modes.sig = None
                build_modes()
                ui.timer(1.0, lambda: build_modes() if modes.sig != (
                    cur_effect(), tuple(state["effects"] if client.connected and state["effects"]
                                        else Preview.EFFECTS)) else None)
                with ui.row().classes("items-center gap-4 w-full"):
                    auto = ui.switch("Auto cycle", value=True, on_change=lambda e: set_auto(e.value))
                    ui.label("Speed").classes("muted")
                    speed = ui.slider(min=20, max=500, value=state["speed"], step=10).classes(
                        "w-40").props("label")
                    speed.on("change", lambda: set_speed(int(speed.value)))
                    ui.button("Identify", icon="travel_explore",
                              on_click=lambda: client.try_cmd("identify")).props("flat")
                offline = ui.label("No tree connected: previewing the effects on the 3D model."
                                   ).classes("muted text-xs")
                ui.timer(1.0, lambda: (
                    auto.set_value(client.telemetry.get("leds", {}).get("auto", auto.value)
                                   if client.connected else preview.auto),
                    speed.value != state["speed"] and speed.set_value(state["speed"]),
                    offline.set_visibility(not client.connected)))

            scenes_card()

            with card("Brightness"):
                with ui.row().classes("items-center w-full no-wrap gap-3"):
                    ui.icon("brightness_6")
                    bright = ui.slider(min=1, max=100, value=100,
                                       on_change=lambda e: None if autob.enabled else
                                       set_brightness(round(e.value * 2.55))
                                       ).props("label-always").classes("grow")
                    ui.label("%").classes("muted")
                with ui.row().classes("items-center gap-3"):
                    ab = ui.switch("Auto (light sensor)", value=autob.enabled,
                                   on_change=lambda e: autob.set_enabled(e.value))
                    ui.button("Calibrate", on_click=autob.calibrate).props("flat dense")
                    ab_info = ui.label().classes("muted text-sm")
                with ui.row().classes("items-center w-full no-wrap gap-3"):
                    ui.label("Auto range").classes("muted")
                    rng = ui.range(min=1, max=100, value={"min": autob.cfg["min_pct"],
                                                          "max": autob.cfg["max_pct"]}
                                   ).props("label").classes("grow")

                    def save_range(e) -> None:
                        autob.cfg["min_pct"], autob.cfg["max_pct"] = e.value["min"], e.value["max"]
                        settings.save()

                    rng.on_value_change(save_range)
                with ui.row().classes("items-center w-full no-wrap gap-3"):
                    ui.label("Full at").classes("muted")

                    def save_full(e) -> None:
                        autob.cfg["lux_full"] = int(e.value)
                        settings.save()

                    ui.slider(min=50, max=3000, step=50, value=autob.cfg["lux_full"],
                              on_change=save_full).props("label").classes("grow")
                    ui.label("lx").classes("muted")

                ui.separator()
                hw = ui.label().classes("muted text-sm")
                with ui.row().classes("items-center w-full no-wrap gap-3"):
                    ui.icon("bolt")
                    cur_lim = ui.slider(min=100, max=1351, value=900, step=10).props(
                        "label-always").classes("grow")
                    ui.label("mA").classes("muted")
                warn = ui.label().classes("text-amber-400 text-sm")

                async def set_limit(e) -> None:
                    await client.try_cmd("power_limit", ma=int(e.value))

                cur_lim.on("change", lambda e: set_limit(type("E", (), {"value": cur_lim.value})))

                def refresh() -> None:
                    t = client.telemetry.get("leds", {})
                    hw_max = client.info.get("led_hw_max_ma", 1351)
                    cur_lim._props["max"] = hw_max
                    if t:
                        if abs(cur_lim.value - t.get("power_limit_ma", cur_lim.value)) > 5 \
                                and not cur_lim.is_ignoring_events:
                            cur_lim.set_value(t["power_limit_ma"])
                        if autob.enabled and autob.applied_pct is not None:
                            bright.set_value(round(autob.applied_pct))
                        elif not autob.enabled and t.get("brightness") is not None:
                            bright.set_value(max(1, round(t["brightness"] / 2.55)))
                    bright.set_enabled(not autob.enabled)
                    hw.text = (f"Max LED current (global brightness ceiling). Hardware maximum "
                               f"{hw_max} mA: every LED full white at 16.1 mA per colour.")
                    warn.text = ("Above ~900 mA the USB-C source must supply ≥1.5 A."
                                 if cur_lim.value > 900 else "")
                    amb = autob.ambient
                    ab_info.text = (f"{autob.status} · room ≈ {amb:.0f} lx"
                                    + (f" → {autob.target_pct:.0f} %" if autob.target_pct else "")
                                    if amb is not None else autob.status)

                ui.timer(1.0, refresh)


def metric(title: str, unit: str = ""):
    with card(title).classes("w-48"):
        v = ui.label("–").classes("metric")
        s = ui.label(unit).classes("muted text-xs")
    return v, s


def sensors_tab() -> None:
    with ui.row().classes("gap-3 flex-wrap"):
        lux, lux_s = metric("Ambient light", "lx · VEML7700")
        temp, temp_s = metric("MCU temperature", "°C")
        vdd, vdd_s = metric("Supply (VDDA)", "mV")
        cur, cur_s = metric("LED current", "mA (estimated)")
        fps, fps_s = metric("Frame rate", "fps")
        ctl, ctl_s = metric("LED drivers", "main · right · left")
        env, env_s = metric("Environment", "BME688")
        imu, imu_s = metric("Motion", "IMU")
        aud, aud_s = metric("Buzzer", "")
        net, net_s = metric("Network", "")
        up, up_s = metric("Uptime", "")
    chart = ui.echart({
        "backgroundColor": "transparent",
        "tooltip": {"trigger": "axis"},
        "legend": {"textStyle": {"color": "#8b9bb4"}},
        "grid": {"left": 50, "right": 50, "top": 40, "bottom": 30},
        "xAxis": {"type": "category", "data": [], "axisLabel": {"color": "#8b9bb4"}},
        "yAxis": [{"type": "value", "name": "lx / mA", "axisLabel": {"color": "#8b9bb4"},
                   "splitLine": {"lineStyle": {"color": "#1c2738"}}},
                  {"type": "value", "name": "°C", "axisLabel": {"color": "#8b9bb4"},
                   "splitLine": {"show": False}}],
        "series": [{"name": "light (lx)", "type": "line", "showSymbol": False, "data": []},
                   {"name": "LED current (mA)", "type": "line", "showSymbol": False, "data": []},
                   {"name": "MCU (°C)", "type": "line", "showSymbol": False, "yAxisIndex": 1,
                    "data": []}],
    }).classes("w-full h-72")

    def refresh() -> None:
        t = client.telemetry
        if not t:
            return
        L, M, A, NT = t["leds"], t["mcu"], t["audio"], t["net"]
        li = t["light"]
        lux.text = f"{li['lux']:.0f}" if li.get("present") else "n/a"
        lux_s.text = (f"lx · gain {li.get('gain')} · raw {li.get('raw')}"
                      + (f" · room ≈ {autob.ambient:.0f} lx" if autob.ambient is not None else ""))
        temp.text = f"{M['temp_c']:.1f}"
        vdd.text = f"{M['vdda_mv']}"
        cur.text = f"{L['current_ma']}"
        cur_s.text = (f"mA · limit {L['power_limit_ma']}"
                      + (f" · scaled {L['power_scale'] / 10.24:.0f} %" if L["power_scale"] < 1024
                         else ""))
        fps.text = f"{L['fps']:.0f}"
        fps_s.text = f"fps · {L['effect']} · live {L['live']}"
        ctl.text = " ".join("●" if c else "○" for c in L["controllers"])
        ctl_s.text = f"main · right · left · {L['i2c_errors']} I²C errors"
        e = t.get("env", {})
        if e.get("present"):
            env.text = f"{e.get('temp_c')} °C"
            env_s.text = f"{e.get('hum_pct')} %rH · {e.get('press_pa', 0) / 100:.0f} hPa · gas {e.get('gas_ohm')} Ω"
        else:
            env.text, env_s.text = "not fitted", "BME688 (DNP on this board)"
        m = t.get("imu", {})
        if m.get("present"):
            imu.text = "{:+.2f} g".format(m["accel_mg"][2] / 1000)
            imu_s.text = f"accel {m['accel_mg']} mg · gyro {m['gyro_mdps']} mdps"
        else:
            imu.text, imu_s.text = "not fitted", "LSM6DSV80X (DNP on this board)"
        aud.text = "playing" if A["playing"] else "idle"
        aud_s.text = f"buffer {A['buffered']} · vol {A['volume']} % · underruns {A['underruns']}"
        net.text = "USB" if NT["usb"] else "–"
        net_s.text = f"ctrl {NT['ctrl_rx']} · DDP {NT['ddp_frames']} · audio {NT['audio_packets']}"
        s = t["uptime_ms"] // 1000
        up.text = f"{s // 3600}h {s // 60 % 60:02d}m"
        up_s.text = f"reset: {t['reset']} · fw {client.info.get('fw', '?')}"
        opts = chart.options
        opts["xAxis"]["data"] = list(history["t"])
        for i, k in enumerate(("lux", "ma", "temp")):
            opts["series"][i]["data"] = list(history[k])
        chart.update()

    ui.timer(1.0, refresh)


def tap_hint(source, running: bool, capture) -> Optional[str]:
    """Explain silence from the macOS system audio tap (permission missing)."""
    if not running or source is None or source.kind != "tap":
        return None
    from . import macos_tap
    if macos_tap.permission() == "denied":
        return ("macOS blocks system audio for RCTree: allow it under Privacy & Security → "
                "Screen & System Audio Recording → System Audio Recording Only.")
    if capture.silent_for() > 4:
        return ("No sound from the system yet. If something is playing, allow RCTree (or the "
                "terminal it runs from) under Privacy & Security → Screen & System Audio "
                "Recording → System Audio Recording Only, then press Start again.")
    return None


def open_audio_privacy() -> None:
    import subprocess
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.settings.PrivacySecurity."
                      "extension?Privacy_AudioCapture"])


def music_tab() -> None:
    sources = list_sources()
    with card("Music sync"):
        ui.label("The LEDs follow whatever the computer plays, analysed from the audio "
                 "signal only.").classes("muted")
        src = ui.select({s.id: s.label for s in sources},
                        value=(settings["music"]["device"] if any(
                            s.id == settings["music"]["device"] for s in sources)
                            else (sources[0].id if sources else None)),
                        label="Audio source").classes("w-full")
        eff = ui.toggle(MUSIC_EFFECTS, value=settings["music"]["effect"])
        with ui.row().classes("items-center w-full no-wrap"):
            ui.label("Gain").classes("muted")
            gain = ui.slider(min=0.2, max=5, step=0.1, value=settings["music"]["gain"]).classes("grow")
        bars = [ui.linear_progress(0, show_value=False).props("rounded size=10px")
                for _ in range(4)]
        with ui.row():
            start = ui.button("Start", icon="play_arrow")
            stop = ui.button("Stop", icon="stop").props("flat")
        err = ui.label().classes("text-red-400")
        hint = ui.row().classes("items-center w-full no-wrap gap-2")
        with hint:
            ui.icon("info", color="amber")
            hint_text = ui.label().classes("text-sm grow")
            ui.button("Open settings", on_click=open_audio_privacy).props("flat dense no-caps")
        hint.set_visibility(False)
        ui.label().classes("muted text-xs").bind_text_from(
            client, "host", lambda h: "Prefer LedFx? It can drive the tree directly: add a DDP "
            f"device at {h or 'the tree address'} with 28 pixels.")

    async def do_start() -> None:
        chosen = next((s for s in sources if s.id == src.value), None)
        settings["music"] = {"device": src.value, "effect": eff.value, "gain": gain.value}
        err.text = await start_music(chosen) or "" if chosen else "no audio source"

    async def do_stop() -> None:
        await stop_music()

    start.on_click(do_start)
    stop.on_click(do_stop)
    eff.on_value_change(lambda e: setattr(music, "effect", e.value))
    gain.on_value_change(lambda e: setattr(music.analyzer, "gain", e.value))

    def refresh() -> None:
        f = music.analyzer.snapshot()
        for b, v in zip(bars, f.bands):
            b.set_value(v if music.running else 0)
        if music.capture.error:
            err.text = music.capture.error
        if renderer.name != "music sync" and music.running:
            music.stop()
        msg = tap_hint(music.source, music.running, music.capture)
        hint.set_visibility(bool(msg))
        hint_text.text = msg or ""

    ui.timer(0.1, refresh)


def buzzer_tab() -> None:
    with card("Play audio on the buzzer"):
        with ui.row().classes("items-center w-full no-wrap"):
            ui.icon("volume_up")
            vol = ui.slider(min=0, max=100, value=settings["buzzer"]["volume"]).props(
                "label").classes("grow")

        async def set_vol(e) -> None:
            settings["buzzer"] = {**settings["buzzer"], "volume": int(e.value)}
            await client.try_cmd("volume", value=int(e.value))

        vol.on("change", lambda e: set_vol(type("E", (), {"value": vol.value})))

        def set_loud(e) -> None:
            buzzer.loudness = e.value
            settings["buzzer"] = {**settings["buzzer"], "loudness": e.value}

        with ui.row().classes("items-center w-full no-wrap gap-2"):
            ui.label("Loudness").classes("muted text-sm")
            ui.toggle({"normal": "Normal", "loud": "Loud", "max": "Max"},
                      value=settings["buzzer"].get("loudness", "loud"), on_change=set_loud
                      ).props("dense no-caps")
            ui.label("applies to the next track").classes("muted text-xs")

        status = ui.label().classes("text-sm")
        ui.label("File (any audio/video format)").classes("muted text-sm mt-2")

        async def uploaded(e) -> None:
            path = Path(tempfile.gettempdir()) / f"rctree_{e.file.name}"
            await e.file.save(path)
            await buzzer.play_file(str(path), e.file.name)

        ui.upload(on_upload=uploaded, auto_upload=True, max_files=1).props(
            "accept=audio/*,video/* flat bordered").classes("w-full")
        with ui.row().classes("items-center w-full no-wrap"):
            url = ui.input("YouTube or any audio link").classes("grow")
            ui.button(icon="play_arrow", on_click=lambda: buzzer.play_url(url.value)
                      ).props("round")
        live_sources = list_sources()
        with ui.row().classes("items-center w-full no-wrap"):
            live = ui.select({s.id: s.label for s in live_sources}, label="Microphone / system audio",
                             value=next((s.id for s in live_sources if "Microphone" in s.label),
                                        live_sources[0].id if live_sources else None)
                             ).classes("grow")

            async def go_live() -> None:
                s = next((x for x in live_sources if x.id == live.value), None)
                if s:
                    await buzzer.play_live(s, s.label)

            ui.button("Live", icon="mic", on_click=go_live)
        ui.button("Stop", icon="stop", color="red", on_click=buzzer.stop).classes("mt-2")

    with card("Tones & melodies"):
        with ui.row().classes("items-center w-full no-wrap"):
            freq = ui.slider(min=200, max=6000, value=2700, step=50).props("label").classes("grow")
            ui.button("Beep", on_click=lambda: client.try_cmd("tone", freq=int(freq.value), ms=300))
        with ui.row().classes("gap-2 flex-wrap"):
            for name, seq in MELODIES.items():
                ui.button(name, on_click=lambda s=seq: client.try_cmd("notes", seq=s)).props("outline")

    def refresh() -> None:
        a = client.telemetry.get("audio", {})
        if buzzer.playing:
            p = f" · {buzzer.progress:.0f} s" if buzzer.progress else ""
            status.text = f"▶ {buzzer.label}{p} · buffer {a.get('buffered', 0)}"
        else:
            status.text = f"idle{' · ' + buzzer.error if buzzer.error else ''}"

    ui.timer(0.5, refresh)


def office_tab() -> None:
    with ui.row().classes("w-full gap-4 items-start no-wrap"):
        with ui.column().classes("w-1/2 gap-4"):
            with card("Teams status light"):
                info = ui.label().classes("text-lg")
                note = ui.label().classes("muted text-xs")
                def set_account(e) -> None:
                    new = None if e.value in (None, "all") else int(e.value)
                    if new == teams.account:
                        return                              # options refresh, not a choice
                    teams.account = new
                    settings["teams_account"] = teams.account
                    teams._started = False                  # re-read the current state

                # the saved choice must be an option before Teams has been read
                n_acc = max(len(teams.states), (teams.account or 0) + 1)
                acc = ui.select({"all": "All accounts (strongest status)",
                                 **{str(i): f"Account {i + 1}" for i in range(n_acc)
                                    if teams.account is not None}},
                                value="all" if teams.account is None else str(teams.account),
                                label="Follow", on_change=set_account).classes("w-full")
                ui.switch("Flash the tip on new notifications").bind_value(state, "teams_flash")
                tsw = ui.switch("Mirror my Teams presence", value=state["teams_on"],
                                on_change=lambda e: set_teams(e.value)
                                if e.value != state["teams_on"] else None)
                ui.timer(1.0, lambda: tsw.value != state["teams_on"] and tsw.set_value(
                    state["teams_on"]))
                with ui.expansion("Colours", icon="palette").classes("w-full"):
                    for p, c in settings["presence_colors"].items():
                        def setc(e, p=p) -> None:
                            settings["presence_colors"][p] = e.value
                            settings.save()
                        ui.color_input(p, value=c, on_change=setc).classes("w-full")

                def refresh() -> None:
                    if teams.log_file is None and state["teams_on"]:
                        info.text, note.text = "Teams log not found", "Is Microsoft Teams running?"
                    else:
                        info.text = (f"{teams.presence or 'reading Teams…'} · {teams.unread} unread"
                                     if state["teams_on"] else "off")
                        accts = " · ".join(f"{i + 1}: {s}" for i, s in enumerate(teams.states))
                        note.text = (f"accounts {accts}" if accts else
                                     f"reading {Path(teams.log_file).name}" if teams.log_file else "")
                        opts = {"all": "All accounts (strongest status)",
                                **{str(i): f"Account {i + 1} (now {s})"
                                   for i, s in enumerate(teams.states)}}
                        if acc.options != opts:
                            acc.set_options(opts, value=acc.value if acc.value in opts else "all")

                ui.timer(1.0, refresh)

            with card("Busy light (manual)"):
                with ui.row().classes("gap-2 flex-wrap"):
                    for label, col in (("Available", "#00c800"), ("Busy", "#ff0000"),
                                       ("Do not disturb", "#a00000"), ("Away", "#ffb000"),
                                       ("Recording", "#ff00ff")):
                        ui.button(label, on_click=lambda c=col, l=label: renderer.start(
                            f"busy light: {l}", lambda t, c=c: solid(parse_hex(c)))
                        ).style(f"background:{col} !important; color:black")

        with ui.column().classes("w-1/2 gap-4"):
            with card("Pomodoro"):
                with ui.row():
                    work = ui.number("Focus min", value=settings["pomodoro"]["work_min"], min=1)
                    brk = ui.number("Break min", value=settings["pomodoro"]["break_min"], min=1)
                pom_label = ui.label().classes("metric")

                def start_pom() -> None:
                    settings["pomodoro"] = {"work_min": work.value, "break_min": brk.value}
                    p = Pomodoro(work.value, brk.value, lambda k: asyncio.ensure_future(chime(k)))
                    state["pomodoro"] = p
                    renderer.start("pomodoro", p.frame)
                    asyncio.ensure_future(chime("focus"))

                async def stop_pom() -> None:
                    state["pomodoro"] = None
                    await renderer.stop("pomodoro")

                with ui.row():
                    ui.button("Start", icon="timer", on_click=start_pom)
                    ui.button("Stop", on_click=stop_pom).props("flat")

            with card("Countdown"):
                with ui.row().classes("items-center"):
                    mins = ui.number("Minutes", value=5, min=0.1, step=1)
                    cd_label = ui.label().classes("metric")

                def start_cd() -> None:
                    c = Countdown(mins.value * 60, lambda k: asyncio.ensure_future(chime(k)))
                    state["countdown"] = c
                    renderer.start("countdown", c.frame)

                with ui.row():
                    ui.button("Start", icon="hourglass_top", on_click=start_cd)
                    ui.button("Stop", on_click=lambda: renderer.stop("countdown")).props("flat")

            with card("CPU load meter"):
                cpu_label = ui.label().classes("metric")

                async def toggle_cpu(e) -> None:
                    if e.value:
                        renderer.start("CPU meter", lambda t: cpu_frame(state["cpu"], t))
                    else:
                        await renderer.stop("CPU meter")

                ui.switch("Show this computer's CPU load on the tree", on_change=toggle_cpu)

    def fmt(s: float) -> str:
        return f"{int(s) // 60:02d}:{int(s) % 60:02d}"

    def refresh2() -> None:
        p = state["pomodoro"]
        pom_label.text = f"{p.phase} {fmt(p.remaining())} · round {p.rounds + 1}" if p and \
            renderer.name == "pomodoro" else ""
        c = state["countdown"]
        cd_label.text = fmt(c.remaining()) if c and renderer.name == "countdown" else ""
        cpu_label.text = f"{state['cpu']:.0f} %"

    ui.timer(0.5, refresh2)


def scene_card(twin: Twin) -> None:
    """Look of the 3D twin, saved in settings["scene"]."""
    c = settings["scene"]

    def setter(key: str, apply=None):
        def set_(e) -> None:
            v = e.value
            c[key] = v if isinstance(v, (bool, str)) else round(float(v), 1)
            settings.save()
            if apply:
                apply()
        return set_

    def row(label: str, make, unit: str = ""):
        """label | element (created inside the row) | unit"""
        with ui.row().classes("items-center w-full no-wrap gap-3"):
            ui.label(label).classes("muted text-sm w-28 shrink-0")
            el = make().classes("grow")
            if unit:
                ui.label(unit).classes("muted text-xs w-6")
        return el

    with card("Scene"):
        ui.label("Studio light").classes("text-sm font-medium")
        auto = ui.switch("Follow the room light (tree's light sensor)", value=c["light_auto"],
                         on_change=setter("light_auto", twin.apply_light))
        with ui.column().classes("w-full gap-1").bind_visibility_from(auto, "value",
                                                                       backward=lambda v: not v):
            row("Brightness", lambda: ui.slider(min=0, max=100, value=c["light_level"], on_change=setter(
                "light_level", twin.apply_light)).props("label"), "%")
        with ui.column().classes("w-full gap-1").bind_visibility_from(auto, "value"):
            rng = row("Dark → bright", lambda: ui.range(
                min=0, max=100, value={"min": c["light_min"], "max": c["light_max"]}).props("label"), "%")

            def set_range(e) -> None:
                c["light_min"], c["light_max"] = e.value["min"], e.value["max"]
                settings.save()
                twin.apply_light()

            rng.on_value_change(set_range)
            row("Full at", lambda: ui.slider(min=20, max=2000, step=10, value=c["light_lux_full"],
                                     on_change=setter("light_lux_full", twin.apply_light)
                                     ).props("label"), "lx")
            live = ui.label().classes("muted text-xs")
            ui.timer(1.0, lambda: live.set_text(
                f"room {twin.lux:.0f} lx → studio {twin.level * 100:.0f} %"
                if twin.lux is not None else "waiting for the light sensor…"))

        ui.separator()
        ui.label("LEDs").classes("text-sm font-medium")
        row("Glow strength", lambda: ui.slider(min=0, max=200, step=5, value=c["glow"],
                                       on_change=setter("glow")).props("label"), "%")
        row("Glow size", lambda: ui.slider(min=30, max=250, step=5, value=c["glow_size"],
                                   on_change=setter("glow_size", twin.apply_glow_size)
                                   ).props("label"), "%")
        row("Dim LED colour", lambda: ui.slider(min=0, max=100, value=c["dim_visibility"],
                                        on_change=setter("dim_visibility")).props("label"), "%")
        ui.label("How much colour a dimmed LED still shows (0 % = true to its brightness)."
                 ).classes("muted text-xs")

        ui.separator()
        ui.label("Camera").classes("text-sm font-medium")
        row("Start view", lambda: ui.select({k: k.capitalize() for k in VIEWS}, value=c["view"],
                                    on_change=setter("view", lambda: twin.view(c["view"]))))
        row("Turntable", lambda: ui.slider(min=0, max=60, step=2, value=c["turntable"],
                                   on_change=setter("turntable", twin.apply_turntable)
                                   ).props("label"), "°/s")
        ui.button("Reset scene settings", icon="restart_alt",
                  on_click=lambda: reset_scene(twin)).props("flat dense")


def reset_scene(twin: Twin) -> None:
    from .settings import DEFAULTS
    settings["scene"].clear()
    settings["scene"].update(DEFAULTS["scene"])
    settings.save()
    twin.apply_light()
    twin.apply_glow_size()
    twin.apply_turntable()
    twin.view(settings["scene"]["view"])
    ui.navigate.reload()


def favorites_card() -> None:
    """Edit the favourite colour swatches used by the colour pickers."""
    with card("Favourite colours"):
        ui.label("Click a swatch to change it. Used by the LED and global colour pickers."
                 ).classes("muted text-sm")
        box = ui.row().classes("gap-2 items-center")

        def build() -> None:
            box.clear()
            with box:
                for i, h in enumerate(settings["favorites"]):
                    with ui.element("div").classes("swatch relative").style(f"background:{h}"):
                        # left click: colour picker; right click: remove
                        ui.color_picker(on_pick=lambda e, i=i: set_fav(i, e.color))
                        with ui.menu().props("context-menu"):
                            ui.menu_item("Remove", on_click=lambda i=i: remove_fav(i))
                if len(settings["favorites"]) < 16:
                    ui.button(icon="add", on_click=lambda: add_fav()).props("flat round dense")

        def set_fav(i: int, color: str) -> None:
            fav = list(settings["favorites"])
            fav[i] = color
            settings["favorites"] = fav
            build()

        def remove_fav(i: int) -> None:
            fav = list(settings["favorites"])
            if len(fav) > 1:
                fav.pop(i)
                settings["favorites"] = fav
                build()

        def add_fav() -> None:
            settings["favorites"] = list(settings["favorites"]) + ["#ffffff"]
            build()

        build()
        ui.label("Right-click a swatch to remove it. Pickers update after a reload."
                 ).classes("muted text-xs")


def phones_card() -> None:
    with card("Phones"):
        ui.label("Control this tree from the RCTree app on a phone on the same network. "
                 "The phone finds this computer by itself (Bonjour); pair it once with a code."
                 ).classes("muted text-sm")
        sw = ui.switch("Allow paired phones to control the tree", value=remote.cfg["enabled"],
                       on_change=lambda e: remote.set_enabled(e.value))
        code = ui.label().classes("text-4xl font-mono").style("letter-spacing: .25em")
        hint = ui.label().classes("muted text-xs")

        def pair() -> None:
            if not remote.running:
                sw.value = True                     # starts the server (on_change)
            remote.new_code()
            refresh()

        ui.button("Pair a phone", icon="smartphone", on_click=pair).props("outline")
        devs = ui.column().classes("gap-1 w-full")
        devs.sig = None

        def refresh() -> None:
            left = remote.code_left()
            code.text = f"{remote.code[:3]} {remote.code[3:]}" if left and remote.code else ""
            hint.text = (f"Enter this code in the phone app ({left // 60}:{left % 60:02d} left)"
                         if code.text else
                         f"Listening on port {remote.port}" if remote.running else "")
            sig = [d["id"] for d in remote.devices()]
            if sig == devs.sig:
                return
            devs.sig = sig
            devs.clear()
            with devs:
                for d in remote.devices():
                    with ui.row().classes("items-center gap-2 no-wrap w-full"):
                        ui.icon("smartphone", color="grey")
                        ui.label(d["name"]).classes("text-sm grow")
                        ui.button("Remove", on_click=lambda i=d["id"]: remote.revoke(i)
                                  ).props("flat dense size=sm color=red")

        ui.timer(1.0, refresh)


def app_card() -> None:
    with card("App"):
        ui.label("Closing the window keeps RCTree running in the menu bar / system tray, "
                 "so Teams, music sync and timers keep working.").classes("muted text-sm")

        def set_plug(e) -> None:
            settings["app"] = dict(settings["app"], open_on_plug=e.value)

        ui.switch("Open the dashboard when a tree is plugged in",
                  value=settings["app"]["open_on_plug"], on_change=set_plug)

        def set_login(e) -> None:
            if e.value != desktop.autostart_enabled():
                ui.notify(f"RCTree {desktop.set_autostart(e.value)}")

        ui.switch("Start at login (in the tray)", value=desktop.autostart_enabled(),
                  on_change=set_login)
        ui.button("Quit RCTree", icon="power_settings_new",
                  on_click=lambda: asyncio.get_running_loop().call_later(0.3, app.shutdown)
                  ).props("flat color=red")


def settings_tab(twin: Twin) -> None:
    with ui.row().classes("w-full gap-4 items-start no-wrap"):
        with ui.column().classes("w-1/2 gap-4"):
            with card("Connection"):
                auto_sw = ui.switch("Find trees automatically", value=settings["host"] == "auto")
                host = ui.input("Tree address", value=client.host if settings["host"] == "auto"
                                else settings["host"])
                host.bind_enabled_from(auto_sw, "value", backward=lambda v: not v)

                def apply_host() -> None:
                    settings["host"] = "auto" if auto_sw.value else host.value
                    if not auto_sw.value:
                        client.set_host(host.value)
                    elif client.host not in [t.tree_ip for t in state["trees"]]:
                        client.set_host("")

                auto_sw.on_value_change(lambda e: apply_host())
                ui.button("Apply", on_click=apply_host).props("flat").bind_visibility_from(
                    auto_sw, "value", backward=lambda v: not v)
                found = ui.column().classes("gap-1 w-full")

                def show_found() -> None:
                    found.clear()
                    with found:
                        for t in state["trees"]:
                            here = t.tree_ip and t.tree_ip == client.host
                            with ui.row().classes("items-center gap-2 no-wrap"):
                                ui.icon("park", color="green" if here else "grey")
                                ui.label(f"RCTree {t.tree_id} · {t.iface} · "
                                         f"{t.tree_ip or 'no address yet'}").classes("text-sm")
                                if not here and t.tree_ip:
                                    ui.button("Control", on_click=lambda i=t.tree_id: pick_tree(i)
                                              ).props("flat dense size=sm")
                    found.sig = [(t.tree_id, t.tree_ip, client.host) for t in state["trees"]]

                found.sig = None
                ui.timer(1.0, lambda: show_found() if found.sig != [
                    (t.tree_id, t.tree_ip, client.host) for t in state["trees"]] else None)
                diag = ui.label().classes("text-sm")
                fix_btn = ui.button("Fix network setup", icon="build").props("outline")

                async def run_diag() -> None:
                    cur = next((t.iface for t in state["trees"] if t.tree_ip == client.host), None)
                    st = await asyncio.to_thread(network.diagnose, cur)
                    diag.text = st.message
                    fix_btn.set_visibility(st.can_fix)
                    fix_btn.st = st

                async def run_fix() -> None:
                    msg = await asyncio.to_thread(network.fix, fix_btn.st)
                    ui.notify(msg)
                    await run_diag()

                fix_btn.on_click(run_fix)
                fix_btn.set_visibility(False)
                ui.button("Check", icon="network_check", on_click=run_diag).props("flat")
                ui.timer(0.5, run_diag, once=True)

            with card("White balance"):
                ui.label("Scale each colour (applied on the tree, after gamma)").classes("muted text-sm")
                wb = {}
                for ch, col in (("r", "red"), ("g", "green"), ("b", "blue")):
                    with ui.row().classes("items-center w-full no-wrap"):
                        ui.label(ch.upper()).style(f"color:{col}")
                        wb[ch] = ui.slider(min=0, max=255, value=255).props("label").classes("grow")

                async def apply_wb() -> None:
                    await client.try_cmd("color_correction", **{k: int(s.value) for k, s in wb.items()})

                for s in wb.values():
                    s.on("change", apply_wb)

        with ui.column().classes("w-1/2 gap-4"):
            with card("Firmware"):
                fw = ui.label().classes("text-sm")
                ui.timer(1.0, lambda: fw.set_text(
                    f"running {client.info.get('fw', '?')} · protocol {client.info.get('proto', '?')}"))
                path = ui.input("Firmware image (.bin)",
                                value=str(FIRMWARE_BIN) if FIRMWARE_BIN.exists() else "").classes("w-full")
                prog = ui.linear_progress(0, show_value=False)
                prog_label = ui.label().classes("muted text-sm")

                async def do_update() -> None:
                    img = path.value.strip()
                    if not Path(img).is_file():
                        ui.notify("choose a firmware .bin", type="negative")
                        return
                    loop = asyncio.get_running_loop()

                    def progress(stage: str, f: float) -> None:
                        loop.call_soon_threadsafe(lambda: (prog.set_value(f),
                                                           prog_label.set_text(f"{stage} {f * 100:.0f} %")))

                    try:
                        await music_stop_all()
                        await client.cmd("dfu", retries=0)
                    except TreeError:
                        pass  # maybe already in the bootloader
                    try:
                        await asyncio.to_thread(dfu.update, img, progress)
                        prog_label.text = "done, the tree restarts"
                        ui.notify("Firmware updated", type="positive")
                    except Exception as e:
                        prog_label.text = f"failed: {e}"
                        ui.notify(f"Update failed: {e}", type="negative")

                ui.button("Update firmware over USB", icon="system_update", on_click=do_update)
                ui.label("Uses the STM32 ROM bootloader (USB DFU). If an update ever fails, "
                         "reflash with an ST-LINK.").classes("muted text-xs")
            with card("Tree"):
                with ui.row():
                    ui.button("Reboot tree", icon="restart_alt",
                              on_click=lambda: client.try_cmd("reboot")).props("outline")
                    ui.button("Identify LEDs", icon="travel_explore",
                              on_click=lambda: client.try_cmd("identify")).props("outline")
            phones_card()
            scene_card(twin)
            favorites_card()
            app_card()


async def music_stop_all() -> None:
    music.stop()
    await buzzer.stop()
    await renderer.stop()


def run(mode: str = "desktop", port: int = 8765, show: bool = True) -> None:
    """mode: "desktop" (window + tray), "background" (tray only, e.g. at login),
    "browser" (web browser, no tray)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    # already running? show it instead of starting a second server
    if desktop.api("state") is not None:
        if mode != "background":
            desktop.api("open")
        print("RCTree is already running.")
        return
    if not desktop.port_free(port):
        print(f"Port {port} is in use by another program; start with --port N.")
        return
    run_cfg.update(token=desktop.new_token(), port=port, mode=mode)

    @app.on_startup
    async def _desktop_start() -> None:
        desktop.write_runtime(port, run_cfg["token"])
        if mode == "browser":
            return
        ch = desktop.Children(port, run_cfg["token"])
        run_cfg["children"] = ch
        has_tray = ch.start_tray()
        if mode == "desktop" or not has_tray:
            ch.open_window()
        asyncio.create_task(window_watch())

    # localhost only: the app controls hardware and must not be reachable from the LAN
    ui.run(host="127.0.0.1", title="RCTree", dark=True, native=False, reload=False, port=port,
           show=show and mode == "browser", favicon=ASSETS / "icon.png", show_welcome_message=False)

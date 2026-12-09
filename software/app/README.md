# RCTree app

Desktop app for the RCTree PCB Christmas tree, talking to it over its USB
network link (see `../firmware/PROTOCOL.md`). Python + [NiceGUI](https://nicegui.io)
(three.js 3D, Quasar UI), runs on macOS, Windows and Linux, as a native
window or in the browser.

## Install

**Packaged app (no Python needed):** download the build for your OS from the
[latest release](https://github.com/RoboticsClubUpatras/RCTree/releases/latest) (`RCTree-macos.zip` with `RCTree.app`,
`RCTree-windows.zip`, `RCTree-linux.tar.gz`), or build it yourself:

```bash
pip install -e ".[build]"
```

```bash
python tools/build_app.py
```

The macOS app is ad-hoc signed, not notarised: the first time, right-click
`RCTree.app` → *Open*. It declares the audio-capture and microphone usage
texts, so macOS asks for those permissions on first use.

## Run from source

From the repository root, one command (or double-click the file):

```bash
./dashboard.command
```

On Windows double-click `dashboard.bat` (Windows 11 details: repository
README, "Windows 11 from source"; it finds or installs Python by itself).
Both call `run.sh` / `run.bat` in this folder, which can also be used directly. The first run creates `.venv`
and installs everything (Python 3.10+ needed); later runs reinstall only when
`pyproject.toml` changed. If the dashboard is already running, the launcher
just opens its window.

| Option | |
|---|---|
| (none) | dashboard window plus a menu bar / tray icon |
| `--background` | tray icon only (this is what *start at login* uses) |
| `--browser` | in the web browser, no tray icon |
| `--host ADDR` | use this tree address for this run; `--host none` = offline preview |
| `--port N` | local port of the dashboard (default 8765) |

## Window, tray and background

RCTree runs as one background process that owns the tree connection, music
sync, Teams and timers; the window and the tray icon are separate processes
talking to it over `127.0.0.1` (with a random per-run token, so web pages
cannot use that API).

- **Closing the window keeps RCTree running** in the menu bar (macOS) or
  system tray (Windows, Linux). The tray menu opens the dashboard, recalls
  favourite scenes, toggles the Teams light and music sync, hands the LEDs
  back to the tree's own effects, and quits.
- **Plugging in a tree opens the dashboard** (*Settings → App*, or the tray).
- **Start at login** (tray only): macOS LaunchAgent, Windows Run key, Linux
  autostart entry.
- Starting RCTree again while it runs just opens its window.
- If a tree's USB adapter is present but the tree stays silent for 5 s,
  RCTree re-enumerates the tree's USB (the network link intermittently
  fails to come up after a boot on macOS; this fixes it), also right after a
  firmware update.
`--browser` opens it in the web browser instead of a window. The app only
listens on 127.0.0.1.

Plug the tree in with a data USB-C cable: it appears as a network adapter
(driverless on Windows 10+, macOS, Linux) and hands the computer an address
itself; the app finds it from the adapter, no address to type. Several
trees can be connected: each has its own id and subnet, and a picker in the
top bar chooses which one the app controls. If a tree is not reachable,
*Settings → Connection* shows what is wrong and offers a one-click fix
(macOS: turn on DHCP for the "RCTree" network service; Linux:
NetworkManager).

## What it does

- **Scenes**: save the current look (effect, speed, brightness, auto cycle,
  or hand-set colours for every LED) under a name, recall it with one click,
  star favourites. Favourites are also in the top bar and the tray menu.
- **Power-up scene**: the chip button next to a scene keeps it on the tree
  itself (in its flash), so the tree shows it every time it powers up, even
  with no computer. The button turns green on the scene the tree holds, and
  the line under the list says what the tree starts with; **Reset to
  default** brings back the slow candy cane at 50 %. Needs firmware with
  scene saving: older trees hide the button (update in *Settings ›
  Firmware*). Music sync and Teams status run on the computer, so they
  cannot be saved on the tree.
- **Offline preview**: with no tree connected, the tree's own effects run in
  the app (Python ports of the firmware effects, same maths and timing) and
  animate the 3D model; effect, speed and auto cycle buttons drive the
  preview.

- **3D digital twin** (full window): the real board geometry from the
  mechanical STEP assembly in a studio light rig. The studio brightness
  follows the room light the tree's VEML7700 measures. Every LED glows in
  the colour the real LED shows, mirrored ~8×/s (effects, DDP from other
  apps, manual colours alike).
- **Per-LED colour**: click an LED (shift/⌘-click for several) → circular
  colour wheel + intensity + white temperature in the left panel.
- **Controls** (top right, right panel):
  - *Control*: colour wheel for all LEDs, every effect as a button, auto
    cycle, speed, identify; brightness, auto-brightness from the light
    sensor (self-calibrating: it subtracts the tree's own light), and the
    global maximum: the LED current cap up to the hardware maximum the
    IS31FL3246 + R_ISET allow (1351 mA, all LEDs full white).
  - *Sensors*: light, MCU temperature, supply, LED current/power scaling,
    fps, driver status, BME688 and IMU (shown as "not fitted" on this
    build), buzzer, network, uptime; history chart.
  - *Music*: LEDs follow whatever the computer plays (audio analysis only:
    4 bands + beat detection; effects use the 3D geometry).
  - *Buzzer*: play any file, YouTube/web link, microphone or system audio
    on the buzzer; tones and melodies. Audio is band-limited to what the
    transducer can play and compressed (*Loudness*: Normal / Loud / Max).
    When playback stops the tree turns the buzzer output fully off (no PWM,
    no hum).
  - *Office*: Microsoft Teams presence light (+ flash on new notifications),
    manual busy light, Pomodoro, countdown, CPU load meter.
  - *Settings*: connection (automatic tree discovery or a fixed address,
    network diagnostics), white balance, firmware update over USB, reboot,
    favourite colours (click to change, right-click to remove), and the
    **Scene**: studio light following the room light (range and the lux
    at which it is full) or a fixed level, LED glow strength and size, how
    much colour dimmed LEDs still show, start view and a turntable.

Only one app-side source (music, Teams, timers, ...) drives the LEDs at a
time; the badge in the top bar shows it, ■ hands the LEDs back to the
tree's own effects.

## System audio for music sync / buzzer

No extra drivers or virtual devices; the sound keeps playing on your
speakers/headphones as usual.

| OS | How |
|---|---|
| macOS 14.2+ | *System audio (this Mac)*: a Core Audio process tap of the system output. macOS asks once for *System Audio Recording* permission (when running from source it is granted to the terminal: *Privacy & Security → Screen & System Audio Recording → System Audio Recording Only*). |
| Windows, Linux | *System audio: ...* (WASAPI / PulseAudio loopback) |
| any | a microphone next to the speakers |

[LedFx](https://www.ledfx.app) was evaluated as the music engine. It is a
complete standalone application (own web server/UI, ~40 dependencies) and
treats LEDs as a strip, so it is not embedded. It can still drive the tree
directly: add a **DDP** device at the tree's address (top bar, e.g.
`10.77.48.1`) with **28** pixels.

## Teams presence

Read from Microsoft Teams' own local log (new Teams on macOS/Windows,
classic Teams as fallback): no Microsoft account, API key or admin consent.

- New Teams starts a new log file every few minutes and logs presence only
  when it changes: RCTree looks back through the rotated logs for the last
  known state and then follows each new file from its start.
- With several accounts signed in, every presence entry lists all of them
  (without saying which is which). By default the strongest status wins
  (presenting / do not disturb > in a meeting / busy > away > available), so
  busy on any account shows busy; *Follow* in the Office tab picks one
  account instead (each account's current status is shown next to it).
- Colours per presence are editable in the Office tab.

## Phones (remote control)

The [mobile app](../mobile/README.md) can control a tree plugged into this
computer. In *Settings › Phones* press **Pair a phone**: this turns on a small
API on the local network (port 5590, advertised with Bonjour as
`_rctree._tcp`) and shows a 6-digit code for 5 minutes. Enter it in the
phone's *Connect* sheet. Each phone gets its own token (only a hash is kept
in `~/.rctree/settings.json`) and can be removed here. The switch above the
button turns the whole feature off. The first time, Windows or macOS may ask
whether RCTree may accept incoming network connections: allow it on private
networks.

## Firmware update

*Settings → Firmware*: the tree reboots into the STM32's ROM USB DFU
bootloader and the image is erased, written and verified over USB (pure
Python: pyusb + bundled libusb, ~12 s). On Windows the bootloader needs the
WinUSB driver (Zadig) once. If an update fails, reflash with an ST-LINK.

## Rebuilding the 3D model

`rctree_app/assets/tree.glb` and `twin_leds.json` come from the Fusion 360
STEP assembly of the three boards,
[`electronics/RCTree/mechanical/Tree_Assy.step`](../../electronics/RCTree/mechanical/Tree_Assy.step):

```bash
pip install -e ".[twin]"
```

```bash
python tools/build_twin.py
```

It drops invisible geometry (copper layers, vias: 1 M → 270 k triangles),
centres the model on the tree axis, makes materials non-metallic, and
matches each LED lens to its firmware pixel index.

## Layout

```
rctree_app/
  main.py          UI (pages, drawers, tabs)
  twin.py          3D digital twin            scene3d/  studio lights, glowing LEDs (three.js)
  client.py        async protocol client      network.py  link diagnostics / fix
  renderer.py      app-side frame sources -> DDP
  autobright.py    VEML7700 auto-brightness   music.py    audio capture + analysis + effects
  buzzer_audio.py  any audio -> buzzer        office.py   Teams, timers, CPU meter
  dfu.py           USB firmware update        color_wheel.*  iro.js colour wheel (MPL-2.0)
  geometry.py      LED positions              settings.py  ~/.rctree/settings.json
  macos_tap.py     macOS system audio tap (Core Audio process tap, no drivers)
  preview.py       offline preview: the firmware effects in Python
  cli.py           command line, run modes
  desktop.py       window/tray processes, local API, start at login
  remote.py        phone remote control: Bonjour, pairing, LAN API
  window.py        dashboard window (pywebview)   tray.py  tray icon (pystray)
  icon.py          app / tray icon (drawn with Pillow)
tools/build_app.py packaged app (PyInstaller): .app / .exe / Linux folder
```

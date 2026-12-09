<p align="center">
  <img src="docs/images/icon.png" alt="RCTree app icon" height="90">
</p>

# RCTree: PCB Christmas Tree

A three-board **PCB Christmas tree** with **28 individually addressable RGB
LEDs**, a light sensor, a buzzer and a USB-C link, plus everything needed to
use it: **Zephyr firmware**, a **USB network interface** that works without
drivers on Windows, macOS and Linux, a **desktop control app** with a live
3D digital twin of the tree, and a **mobile app** for Android and iOS.

The main board and two half boards slot together into a four-bladed tree. Plug
it into a computer and it shows up as a network adapter; the app finds it on
its own, mirrors every LED on the 3D model in real time, and adds music sync,
buzzer audio playback, Microsoft Teams presence lighting and other office
tricks.

A redesign of the Robotics Club (University of Patras) PCB Christmas tree.

<p align="center">
  <img src="docs/images/app_twin_iso.png" alt="The 3D digital twin in the control app, LEDs mirrored from the real tree" height="380">
  &nbsp;
  <img src="docs/images/render_main_top.png" alt="Main board, top render" height="380">
  &nbsp;
  <img src="docs/images/render_halves_top.png" alt="Half board, top render" height="380">
  <br><em>The digital twin in the control app (rainbow effect, mirrored live from the tree) · main board · half board</em>
</p>

---

## Videos

Click a clip or its **▶ Watch video** button to play the full video
(MP4). The previews loop a few seconds of each.

<table>
  <tr>
    <td align="center" width="50%">
      <a href="docs/videos/app_control.mp4"><img src="docs/videos/app_control.gif" alt="App control - video, click to play" width="270"></a>
      <br><a href="docs/videos/app_control.mp4"><img src="https://img.shields.io/badge/%E2%96%B6%20Watch%20video-0%3A48%20%C2%B7%20no%20sound-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Watch the app control video"></a>
      <br><b>App control</b>
      <br><em>The desktop app driving the tree: effects, colours and the live 3D twin</em>
    </td>
    <td align="center" width="50%">
      <a href="docs/videos/music_sync.mp4"><img src="docs/videos/music_sync.gif" alt="Music sync - video, click to play" width="270"></a>
      <br><a href="docs/videos/music_sync.mp4"><img src="https://img.shields.io/badge/%E2%96%B6%20Watch%20video-0%3A20%20%C2%B7%20sound%20on-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Watch the music sync video"></a>
      <br><b>Music sync</b>
      <br><em>The LEDs following the music playing on the computer</em>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <a href="docs/videos/flashing.mp4"><img src="docs/videos/flashing.gif" alt="Flashing - video, click to play" width="270"></a>
      <br><a href="docs/videos/flashing.mp4"><img src="https://img.shields.io/badge/%E2%96%B6%20Watch%20video-0%3A10%20%C2%B7%20no%20sound-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Watch the flashing video"></a>
      <br><b>Flashing</b>
      <br><em>The whole tree flashing in full colour in a dark room</em>
    </td>
    <td align="center" width="50%">
      <a href="docs/videos/candycane.mp4"><img src="docs/videos/candycane.gif" alt="Candy cane - video, click to play" width="270"></a>
      <br><a href="docs/videos/candycane.mp4"><img src="https://img.shields.io/badge/%E2%96%B6%20Watch%20video-0%3A15%20%C2%B7%20no%20sound-FF0000?style=for-the-badge&logo=youtube&logoColor=white" alt="Watch the candy cane video"></a>
      <br><b>Candy cane</b>
      <br><em>The candy-cane effect: red and white stripes spiralling up the tree</em>
    </td>
  </tr>
</table>

---

## Quick start

1. Plug the assembled tree into a computer with a **data** USB-C cable. It
   plays a short jingle, the status LED blinks once a second and the LEDs
   show a slow candy cane (or the scene you saved on it from the app). The
   other effects are chosen from the app.
2. Start the control dashboard, either way:
   - **Packaged app** (no Python needed): `RCTree.app` / `RCTree.exe` from
     the [latest release](https://github.com/RoboticsClubUpatras/RCTree/releases/latest), see the
     [app README](software/app/README.md#install).
   - **From source**, one command from the repository root:

     ```sh
     ./dashboard.command
     ```

     On macOS you can also double-click `dashboard.command` in Finder; on
     Windows double-click `dashboard.bat`. The first run sets up a Python
     environment (Python 3.10+ needed, a minute or two).
   - **Windows 11 from source** (no `.exe`): see
     [below](#windows-11-from-source).
3. The app finds the tree by its USB network adapter; no address to type.
   Closing the window keeps RCTree in the menu bar / system tray; starting it
   again, or plugging a tree in, brings the window back.
4. On a phone: install the [mobile app](#mobile-app) and plug the tree into
   the phone, or control the computer's tree over Wi-Fi.

### Windows 11 from source

No admin rights needed (works on a locked-down work laptop). One command in
**PowerShell** (needs [Git](https://git-scm.com/download/win), or download
the repository as a ZIP and skip the clone):

```powershell
git clone https://github.com/RoboticsClubUpatras/RCTree; .\RCTree\dashboard.bat
```

After that, **double-click `dashboard.bat`** in the RCTree folder (or pin a
shortcut to it to the Start menu or taskbar). What it does:

1. Uses an installed Python 3.10+ if there is one. If not, it fetches
   [uv](https://docs.astral.sh/uv/) (one portable `.exe`, into
   `software\app\.tools`), which downloads a private Python into your user
   profile: nothing is installed system-wide, no admin prompt.
2. First run only: creates `software\app\.venv` and installs the app (a few
   minutes). Later runs start right away and reinstall only when the
   dependencies changed.
3. Starts the dashboard window and the tray icon; its console stays
   minimised in the taskbar. Closing the window keeps RCTree in the tray;
   quit from the tray menu.

`dashboard.bat --browser` opens the dashboard in the web browser instead.

**Even simpler, no Python at all:** download `RCTree-windows.zip` from the
[latest release](https://github.com/RoboticsClubUpatras/RCTree/releases/latest), unzip it anywhere in your user folder and run
`RCTree.exe` (nothing is installed).

What needs no admin rights: the tree's USB network adapter (Windows' built-in
driver), the dashboard (it only listens on this computer), reading Teams'
logs (in your profile). What does: firmware updates over USB need a one-time
WinUSB driver for the STM32 bootloader (Zadig), so update the firmware from
another computer or with an ST-LINK.

---

## Contents

- [Videos](#videos)
- [Electronics](#electronics)
- [Firmware](#firmware)
- [USB network interface](#usb-network-interface)
- [Control app](#control-app)
- [Mobile app](#mobile-app)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [Status and credits](#status-and-credits)
- [License](#license)

---

## Electronics

Three boards, designed in **KiCad 10**: a **main board** carrying the MCU,
sensors, buzzer, USB-C and 12 LEDs, and two identical **half boards** with 8
LEDs and their own LED driver each. The halves plug into the main board's two
board-to-board connectors at right angles, giving four blades with LEDs on
every tier and on both faces.

Every board has its own **IS31FL3246** 36-channel constant-current driver, one
per I²C bus, so a missing or faulty half never takes the rest of the tree down.

### Main board

| Function | Part |
|---|---|
| MCU | ST **STM32G0B1KBT3** (Cortex-M0+, 64 MHz, 128 KB flash, 144 KB RAM, LQFP32) |
| LED driver | ISSI **IS31FL3246** (36 ch, I²C1 @0x33, R_ISET 4.7 kΩ) |
| LEDs | Würth `150120M183000` 1206 RGB ×12 |
| Ambient light | Vishay **VEML7700** (I²C) |
| Touch | Microchip **MTCH102**, two pads (TS1 front, TS2 back) |
| Buzzer | Same Sky `CMT-0525-75-SMT` magnetic transducer, driven by a BSS138 |
| Power | USB-C (`UJ20-C`), PTC fuse, TI **TPS631000** buck-boost to 3.3 V (LDO footprint `LDFM33` as an alternative) |
| Protection | TVS on VBUS, `TPD2EUSB30` ESD on D+/D− |
| RTC crystal | Abracon `ABS06` 32.768 kHz (Y1) |
| Debug | SWD on JST-SH 5-pin (J1) and Cortex 10-pin (J2, DNP) |
| Expansion | SPI header (J6), spare GPIOs (J3) |
| Not fitted (DNP) | Bosch **BME688** environmental sensor, ST **LSM6DSV80X** IMU |

<p align="center">
  <img src="docs/images/render_main_top.png" alt="Main board, top" height="300">
  &nbsp;
  <img src="docs/images/render_main_bottom.png" alt="Main board, bottom" height="300">
  &nbsp;
  <img src="docs/images/render_main_iso.png" alt="Main board, 3D view" height="300">
  <br><em>Main board: top · bottom · 3D view</em>
</p>

### Half boards

Each half carries an **IS31FL3246** and 8 RGB LEDs and connects to the main
board over a Kyocera board-to-board connector (J4 right half, J5 left half),
on its own I²C bus (I²C2 / I²C3). Both halves are the same board; the left one
is simply fitted the other way round.

<p align="center">
  <img src="docs/images/render_halves_top.png" alt="Half board, top" height="300">
  &nbsp;
  <img src="docs/images/render_halves_bottom.png" alt="Half board, bottom" height="300">
  &nbsp;
  <img src="docs/images/render_halves_iso.png" alt="Half board, 3D view" height="300">
  <br><em>Half board: top · bottom · 3D view</em>
</p>

### LED power budget

The LEDs are common-anode on the USB 5 V rail. At R_ISET 4.7 kΩ each colour
channel runs at up to **16.1 mA**, so all 28 LEDs at full white would draw
about **1.35 A**. The firmware estimates the LED current every frame and scales
the whole frame down to stay under a cap: **900 mA** by default, adjustable in
the app up to the hardware maximum.

### Design notes

- Source `.kicad_sch` / `.kicad_pcb` files live under
  [`electronics/`](electronics); the mechanical STEP assembly of the three
  boards, used for the 3D twin, is
  [`electronics/RCTree/mechanical/Tree_Assy.step`](electronics/RCTree/mechanical/Tree_Assy.step).
- LED positions, facing directions, tiers and blades are generated **from the
  PCB files** (`software/firmware/scripts/gen_led_geometry.py`), so effects and
  the 3D twin always match the real layout.
- Bring-up findings: an I²C line on one half held at ~1 V turned out to be a
  solder fault on the driver (fixed by a reflow); on the first main board IC4
  (MTCH102) never reports a touch, a fault on that board: the touch pads work
  on the others.

<p align="center">
  <img src="docs/images/led_geometry.svg" alt="Generated LED map: oblique and top view with pixel indices" width="640">
  <br><em>LED map generated from the PCB files: oblique and top view with pixel indices</em>
</p>

---

## Firmware

Zephyr **4.4** firmware in [`software/firmware`](software/firmware), set up as a
Zephyr module with its own board definition (`rctree`) and an
**IS31FL3246** driver. It is layered so new inputs (network, touch, ...) never
touch the LED code:

```
 effects / network (control, DDP) / touch
          │
 led_fx   effect engine: one thread, 50 fps, playlist, pause/resume
          │
 led_ctrl framebuffer → colour correction → brightness → gamma → power cap
          │  only changed channel ranges are written
 is31fl3246 driver ×3  (I²C1 / I²C2 / I²C3)
```

**What it does**

- **Effects:** cascade, rainbow, spin (lighthouse), twinkle, candy cane,
  breathe and walk (one LED at a time in white). Each effect is one file
  that registers itself and uses the 3D LED geometry. After power-up the
  tree shows a **slow candy cane** at 50 % brightness; the other effects
  (and auto mode, which cycles through them every 15 s) are chosen from the
  app.
- **Power-up scene**: a scene saved from the desktop or mobile app (an
  effect with its speed and auto mode, or hand-set colours, plus brightness
  and white balance) is kept in the last flash page and replaces the candy
  cane at power-up. Firmware updates do not erase it.
- **Boot jingle**: the opening of "Jingle Bells" on the buzzer at every
  power-up (can be turned off in Kconfig).
- **Status LED** blinks once a second from a kernel timer, whatever else is
  happening, and double-blinks while an LED controller is missing.
- **Non-blocking hardware:** a half that is unplugged or a driver that does
  not answer is re-probed every second and picked up when it appears. DNP
  sensors are reported as "not fitted".
- **Identify sequence** on demand from the app (or at boot, in Kconfig):
  boards, facing directions, tiers, then a walk through every pixel index,
  to check the geometry on the real tree.
- **Sensors:** VEML7700 light, MCU temperature, supply voltage, LED current
  estimate.
- **Buzzer:** tones, melodies and 8 kHz PCM audio over the network. When audio
  stops, the PWM output is driven fully off, so there is no hum.
- **Firmware update over USB** through the STM32's ROM DFU bootloader, with
  no extra bootloader taking flash space.

Build and flash with an ST-LINK (details in the
[firmware README](software/firmware/README.md)):

```sh
cd software/firmware
source scripts/env.sh
west build -b rctree -d build app
west flash -d build
```

After that, updates go over USB from the app (*Settings → Firmware*). Each
[release](https://github.com/RoboticsClubUpatras/RCTree/releases/latest)
includes the prebuilt firmware (`rctree-firmware-<version>.bin`, plus `.hex`
for an ST-LINK). The
128 KB flash is ~84 % used; the README explains where the space went.

---

## USB network interface

Over USB the tree is a **CDC-NCM network adapter**, driverless on Windows 10+,
macOS and Linux. It runs its own small DHCP server, so the computer gets an
address automatically, and it advertises no router or DNS, so the computer's
internet connection is unaffected.

Every tree derives its **identity from the chip's unique ID**: a 6-digit tree
id, its own MAC addresses and its own subnet (`10.77.N.1` for the tree,
`10.77.N.2` for the computer). Several trees can be plugged into one computer
at the same time.

| UDP port | Service |
|---|---|
| 5577 | JSON control and telemetry: effects, speed, brightness, power cap, every LED individually, sensors, sound, reboot, DFU |
| 4048 | [DDP](http://www.3waylabs.com/ddp/) pixel stream (xLights, LedFx, ...) |
| 5578 | 8 kHz PCM audio for the buzzer |

The full protocol is in [`PROTOCOL.md`](software/firmware/PROTOCOL.md).
`software/firmware/scripts/rctree.py` is a dependency-free command-line
client that finds the tree on its own:

```sh
python3 software/firmware/scripts/rctree.py status
python3 software/firmware/scripts/rctree.py effect rainbow
python3 software/firmware/scripts/rctree.py pixel 4 ff0000
```

Zephyr 4.4's NCM class never brought the link up on macOS (the host
selects data alternate 1, then 0, and waits for a notification the class
only sends at alternate 1). The firmware therefore carries a small fork of
the class that fixes this and sets the per-tree MAC addresses.

---

## Control app

A dark-mode desktop app in [`software/app`](software/app), written in Python
with [NiceGUI](https://nicegui.io) (three.js 3D, Quasar UI). It runs as a
native window on macOS, Windows and Linux, or in the browser, and only
listens on `127.0.0.1`.

<p align="center">
  <img src="docs/images/app_controls.jpg" alt="Control tab: colour wheel for all LEDs, effects, brightness and current cap" width="100%">
  <br><em>Control tab: colour wheel for all LEDs, every effect, speed, brightness, auto-brightness and the LED current cap</em>
</p>

### 3D digital twin

The model is built from the **mechanical STEP assembly** (copper, vias and
lenses stripped: 1 M → 270 k triangles), lit by a studio light rig and fills
the window. Every LED glows in the colour the real LED shows, mirrored about 8
times a second, whatever is driving it: the tree's own effects, the app, or
another program over DDP. The studio brightness follows the room light the
tree's VEML7700 measures, or can be set by hand.

<p align="center">
  <img src="docs/images/app_led_picker.jpg" alt="LED picker: click LEDs on the model to colour them" width="49%">
  <img src="docs/images/app_twin_front.png" alt="Front view of the digital twin" width="30%">
  <br><em>Click any LED on the model (shift-click for several) to open the colour wheel · front view</em>
</p>

### Features

| Tab | What it does |
|---|---|
| **Control** | Circular colour wheel with intensity and white temperature for all LEDs; every effect as a button, auto cycle, speed; brightness, **auto-brightness** from the light sensor (self-calibrating: it subtracts the tree's own light); global maximum current up to the chip and LED limit |
| **Sensors** | Light, MCU temperature, supply, LED current and power scaling, frame rate, driver status, DNP sensors shown as not fitted, network, uptime, history chart |
| **Music** | LEDs follow whatever the computer plays, from the audio alone: 4 bands, beat detection, 5 geometry-aware effects. System audio is captured without extra drivers, and the sound keeps playing on the speakers |
| **Buzzer** | Play any file, YouTube or web link, microphone or system audio on the buzzer, band-limited and compressed for a small transducer (*Loudness*: Normal / Loud / Max); tones and melodies |
| **Office** | Microsoft Teams presence light from Teams' local log (no account or API needed) with a flash on new notifications, busy light, Pomodoro, countdown, CPU load meter |
| **Settings** | Automatic tree discovery and network diagnostics with one-click fixes, white balance, firmware update over USB, favourite colours, the scene (studio light, LED glow, start view, turntable), open on plug-in, start at login, **Phones**: pair phones for remote control |

**Also:**

- **Scenes**: save the current look (effect and its settings, or hand-set
  colours for every LED), recall it with one click, star favourites; they
  are in the top bar and the tray menu too. The chip button next to a scene
  keeps it on the tree for power-up, so it starts that way with no
  computer.
- **Offline preview**: with no tree connected, the tree's effects run in the
  app (ports of the firmware effects, same maths and timing) and animate the
  model.
- **Menu bar / tray**: closing the window keeps RCTree running, so the Teams
  light, music sync and timers keep going. The tray menu opens the
  dashboard, recalls scenes, toggles Teams and music, and quits. Plugging a
  tree in opens the dashboard; RCTree can start at login.
- **Installable app**: `.app` (macOS), `.exe` (Windows) and a Linux build
  from GitHub Actions, no Python needed.

<p align="center">
  <img src="docs/images/app_sensors.jpg" alt="Sensors tab" width="49%">
  <img src="docs/images/app_music.jpg" alt="Music tab" width="49%">
  <br><em>Sensors · Music sync</em>
</p>
<p align="center">
  <img src="docs/images/app_buzzer.jpg" alt="Buzzer tab" width="49%">
  <img src="docs/images/app_office.jpg" alt="Office tab" width="49%">
  <br><em>Buzzer audio · Office tools</em>
</p>
<p align="center">
  <img src="docs/images/app_settings.jpg" alt="Settings tab" height="340">
  &nbsp;
  <img src="docs/images/app_settings_app.jpg" alt="Favourite colours and App settings" height="340">
  <br><em>Settings: connection, firmware, white balance, scene · favourite colours and the app (tray, open on plug-in, start at login)</em>
</p>

**System audio capture**, used by music sync and the buzzer:

| OS | How |
|---|---|
| macOS 14.2+ | Core Audio process tap of the system output (asks once for *System Audio Recording* permission) |
| Windows, Linux | WASAPI / PulseAudio loopback |
| any | a microphone next to the speakers |

[LedFx](https://www.ledfx.app) was evaluated as the music engine. It is a
complete standalone application with its own server and UI, so it is not
embedded, but it can drive the tree directly as a DDP device with 28 pixels.

More in the [app README](software/app/README.md).

---

## Mobile app

The same control from a phone: **Android and iOS**, one Flutter app in
[`software/mobile`](software/mobile). Plug the tree into the phone with a
USB-C cable, or control a tree that is plugged into a computer running the
desktop app, over Wi-Fi.

<p align="center">
  <img src="docs/images/mobile/1_lights.png" width="19%" alt="Lights: effects">
  <img src="docs/images/mobile/3_colour_picker.png" width="19%" alt="Colour wheel">
  <img src="docs/images/mobile/5_music.png" width="19%" alt="Music sync">
  <img src="docs/images/mobile/6_sound.png" width="19%" alt="Buzzer piano">
  <img src="docs/images/mobile/7_tree.png" width="19%" alt="Live sensors and power">
  <br><em>Effects · colour wheel (whole tree or paint single LEDs) · music sync · buzzer · live sensors and the phone power limit</em>
</p>

| | |
|---|---|
| **USB-C, Android** | The app speaks the tree's USB network protocol itself (user-space CDC-NCM over USB host): no root, no driver, opens when the tree is plugged in. Firmware updates over the same cable |
| **USB-C, iPhone / iPad** | iOS 17+ uses the tree as a USB Ethernet adapter; the app talks to it over that link |
| **Wi-Fi** | The desktop app advertises itself with Bonjour; pair once with a 6-digit code from *Settings › Phones*. Everything the dashboard does, including Teams status and the computer's system-audio music sync |
| **Nothing connected** | The tree's effects run on the phone (preview) |
| **Power** | While the phone powers the tree, the LED current is capped (400 mA, adjustable) and lowered automatically after a brownout |

Builds: `RCTree-android.apk` and `RCTree-ios-unsigned.ipa` from the
[releases](https://github.com/RoboticsClubUpatras/RCTree/releases). The iOS
app installs without Xcode with Sideloadly and an Apple ID (steps in the
[mobile README](software/mobile/README.md#installing-on-an-iphone-without-xcode)). More in the
[mobile README](software/mobile/README.md).

<p align="center">
  <img src="docs/images/mobile/8_connect.png" width="24%" alt="Connect: USB-C or a computer">
  <img src="docs/images/mobile/9_remote.png" width="24%" alt="Remote control through the desktop app">
  <br><em>Connect: USB-C or a computer on the network · a tree controlled through the desktop app (Teams status)</em>
</p>

---

## Carrying case

A 3D-printable clamshell case for the tree taken apart: the main board and
both halves lie flat, each in a **seat** that follows its outline (made from
the board's own 3D model), split at the board's mid-plane so the edge is held
between tray and lid. Smooth **reliefs** clear the components; lead-in
chamfers on every pocket, chamfered outer edges, finger scoops, and a
**snap fit** (no screws or magnets). In the tray the main board and the
right half lie component side up, the left half component side down.

<p align="center">
  <img src="docs/images/case_v1_photo.jpg" alt="The printed tray with the main board and both halves in place" height="420">
  &nbsp;
  <img src="docs/images/case_v1.png" alt="Case tray and lid, top view" height="210">
  <br><em>The printed tray with all three boards in place · the tray (left) and lid (right, as printed: outer face down), 117 × 123 mm</em>
</p>

- Print [`rctree_case_tray_v1.3mf`](mechanical/case/printed_v1/rctree_case_tray_v1.3mf)
  and [`rctree_case_lid_for_v1_tray.3mf`](mechanical/case/printed_v1/rctree_case_lid_for_v1_tray.3mf)
  as exported: no supports, 0.2 mm layers, PLA or PETG.
- Closing: the tray's 2 mm rim wraps the lid's stepped edge; four slotted
  tabs on the long sides click a 45° bead into a groove around the lid
  (0.25 mm interference, ~1.3 % strain at the tab root). Closed, the bead
  rests in the slightly deeper groove, so nothing stays under load. Lift the
  lid at the finger notches on the short sides.
- No wall or fin is thinner than 2 mm (5 perimeters at 0.4 mm).
- The lid accounts for every component, fitted or not (courtyard and 3D
  model of each footprint), with 1 mm room for solder and relief over
  through-hole leads, and it was **collision-tested** with the real 3D
  boards in the closed case: nothing touches, components keep ≥ 0.5 mm.

  | Fit | Tray | Lid |
  |---|---|---|
  | Board outline to seat | 0.35 mm per side | 0.45 mm per side |
  | Board thickness | 0.1 mm | 0.1 mm (0.2 mm play in total) |
  | Components to relief | 0.6 mm sideways, 0.5 mm in height | 1.0 mm sideways, 0.8 mm in height |
  | Snap: step to rim / bead | 0.15 mm per side / 0.40 mm bead | (groove 0.1 mm deeper than the bead) |
  | Bed-side edge | 0.6 mm chamfer | 0.4 mm chamfer |

- Files and generators: [`mechanical/case/printed_v1/`](mechanical/case/printed_v1)
  (`build_case_v1.py` rebuilds the tray, `lid_for_printed_tray.py` the lid
  with its collision test; needs KiCad for the board models).
- **Labels**: square 100 × 100 mm stickers for the lid (the tree, Christmas
  greetings, QR codes to this repository and the club) and the tray (how to
  use it), in [`mechanical/case/label/`](mechanical/case/label). Print
  `rctree_labels_A4.pdf` at 100 % on white sticker paper and cut on the
  marks; `make_label.py` regenerates them (`--size` for another size) and
  checks that every QR code reads back.

<p align="center">
  <img src="mechanical/case/label/rctree_label_front.png" width="40%" alt="Front label">
  <img src="mechanical/case/label/rctree_label_back.png" width="40%" alt="Back label">
</p>

---

## Repository layout

```
dashboard.command / .bat     start the control dashboard (one command)
.github/workflows/app.yml    builds the installable app for macOS, Windows, Linux
.github/workflows/mobile.yml builds the mobile app for Android (APK) and iOS
electronics/
  RCTree/                    main board (KiCad), mechanical STEP assembly
  RCTree_Halves/             half board (KiCad)
software/
  firmware/                  Zephyr module: board, drivers, libraries, app
    PROTOCOL.md              network protocol reference
    geometry/                generated LED map (JSON, CSV, SVG)
    scripts/                 host CLI, geometry generator, logs, USB recovery
  app/                       desktop control app (Python, NiceGUI)
    rctree_app/remote.py     phone remote control: Bonjour, pairing, LAN API
    tools/build_twin.py      STEP assembly → 3D model for the twin
    tools/build_app.py       installable app (PyInstaller)
  mobile/                    mobile app for Android and iOS (Flutter)
  mcu/                       STM32CubeMX pin plan (mcu.ioc)
mechanical/case/printed_v1/  3D-printable carrying case: tray + lid (3MF) and generators
mechanical/case/label/       case stickers (front + back), print-ready PDF/PNG and generator
docs/videos/                 demo videos (MP4) and their looping previews
docs/
  images/                    renders and screenshots used here
  development-notes.md       how it was built, decisions, bring-up, issues
```

---

## Documentation

| Document | Contents |
|---|---|
| [`software/firmware/README.md`](software/firmware/README.md) | Hardware pin map, firmware architecture, build, flash, logs, LED geometry, effects, flash budget, recovery |
| [`software/firmware/PROTOCOL.md`](software/firmware/PROTOCOL.md) | Every control command, telemetry fields, DDP, audio, firmware update |
| [`software/app/README.md`](software/app/README.md) | Running the app, features, system audio, Teams, rebuilding the 3D model |
| [`software/mobile/README.md`](software/mobile/README.md) | The mobile app: USB-C on Android and iOS, remote control through the desktop app, building |
| [`docs/development-notes.md`](docs/development-notes.md) | The full development log: bring-up findings, design decisions, what was tried and why, known issues |

---

## Status and credits

- **Hardware:** main board and two halves assembled and working (all 28
  LEDs, light sensor, buzzer, USB, touch pads: front = next effect, back =
  auto mode on/off; on the first board IC4 is faulty). BME688 and IMU not
  fitted.
- **Firmware:** effects (a slow candy cane after power-up, the rest from the
  apps), USB network link (one firmware for Windows, macOS and Linux),
  telemetry, per-LED control, DDP, buzzer audio, USB firmware update, boot
  jingle. Known issue: on macOS the link intermittently does not come up
  after a boot; the app detects this and re-enumerates the tree's USB, so it
  is back within ~15 s.
  Planned: RTC on the Y1 crystal with an on/off schedule (a first attempt
  was reverted, see the development notes).
- **App:** 3D twin, LED and global control, scenes, offline preview,
  sensors, music sync, buzzer audio, office tools, automatic discovery of
  several trees, menu bar / tray mode, start at login, installable builds,
  pairing with phones for remote control.
- **Mobile app:** Android and iOS, over USB-C or through the desktop app on
  the same Wi-Fi; built by CI. Not yet tried on real phones over USB-C.
- **Author:** Ilias Kringos, `ilkringos@gmail.com`
- **License:** open source with attribution, see [License](#license).

---

## License

Free to use, modify, share and sell, **as long as you credit the project**:
*"RCTree by Ilias Kringos (https://github.com/RoboticsClubUpatras/RCTree)"*, and say if
you changed it.

| Part | License |
|---|---|
| Software: firmware, desktop and mobile apps, scripts, case and label generators | [Apache License 2.0](LICENSE) (keep the [`NOTICE`](NOTICE) file) |
| Hardware (KiCad files), carrying case models, docs, photos, videos | [CC BY 4.0](LICENSE-CC-BY-4.0.txt) |
| Vendored iro.js colour wheel | MPL-2.0 (its own license) |

[![License: Apache-2.0](https://img.shields.io/badge/software-Apache--2.0-blue)](LICENSE)
[![License: CC BY 4.0](https://img.shields.io/badge/hardware%20%26%20docs-CC%20BY%204.0-lightgrey)](LICENSE-CC-BY-4.0.txt)

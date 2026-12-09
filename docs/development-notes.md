# RCTree development notes

How the RCTree software was built on top of the existing hardware design: what
was done, in what order, the decisions behind it, what went wrong on the
bench and how it was fixed. The reference documentation lives next to the
code (see the [README](../README.md#documentation)); this file is the story
and the reasoning.

## Contents

- [1. Understanding the design](#1-understanding-the-design)
- [2. Firmware foundation](#2-firmware-foundation)
- [3. Hardware bring-up](#3-hardware-bring-up)
- [4. Touch pads](#4-touch-pads)
- [5. USB network interface](#5-usb-network-interface)
- [6. Control app](#6-control-app)
- [7. Second round: identity, NCM, audio, scene settings](#7-second-round-identity-ncm-audio-scene-settings)
- [8. RTC and schedule: the incident](#8-rtc-and-schedule-the-incident)
- [9. Completing the app](#9-completing-the-app)
- [10. Boot jingle and the intermittent USB link](#10-boot-jingle-and-the-intermittent-usb-link)
- [11. Teams presence that actually follows Teams](#11-teams-presence-that-actually-follows-teams)
- [12. Mobile app and phone remote control](#12-mobile-app-and-phone-remote-control)
- [13. Known issues and next steps](#13-known-issues-and-next-steps)

---

## 1. Understanding the design

Everything started from the KiCad files and the STM32CubeMX pin plan
(`software/mcu/mcu.ioc`):

- **Main board** (`electronics/RCTree`): STM32G0B1KBT3, one IS31FL3246 driving
  12 RGB LEDs, VEML7700 light sensor, MTCH102 touch controller with two pads,
  magnetic buzzer on TIM15 through a BSS138, USB-C with ESD/TVS and a PTC,
  TPS631000 buck-boost to 3.3 V, 32.768 kHz crystal, SWD, SPI header and two
  board-to-board connectors for the halves. BME688 and LSM6DSV80X are
  footprints only (DNP).
- **Half boards** (`electronics/RCTree_Halves`): one IS31FL3246 and 8 RGB
  LEDs each, one board design used for both sides.
- Each driver sits alone on its own I²C bus (I²C1/2/3), all at address 0x33.
  That turned out to matter: a faulty half cannot disturb the others.
- LEDs are common anode on VBUS. With R_ISET 4.7 kΩ a channel is 16.1 mA, so
  28 LEDs at full white is ~1.35 A, more than a typical USB port gives. A
  software current cap was needed from day one (900 mA default).

## 2. Firmware foundation

**Zephyr 4.4**, as an out-of-tree module so the board, bindings and drivers
are reusable (`software/firmware`).

- **Board `rctree`**: DTS with all three I²C buses, custom I²C timing
  (`0x7032050B`), the shared I²C2/3 interrupt (`CONFIG_SHARED_INTERRUPTS`), DNP
  sensors disabled, HSI48 trimmed by CRS from USB SOF (crystal-less USB).
- **IS31FL3246 driver** (`drivers/led`): Zephyr LED API plus a 10-bit extended
  API, writes only the changed channel ranges.
- **`led_ctrl`**: framebuffer, colour correction, brightness, a gamma table
  generated at build time (no soft-float `powf`), and the power cap that
  scales a frame when its estimated current exceeds the budget.
- **`led_fx`**: one effect thread at 50 fps, playlist, pause/resume, "play
  once" for identify/flash. Effects register themselves (`LED_FX_DEFINE`), so
  adding one is a single file.
- **LED geometry generated from the PCBs**
  (`scripts/gen_led_geometry.py`): position, copper side and the driver
  output on each cathode pad → JSON/CSV/SVG and a C table with named indices.
  Effects use height, azimuth, tier and blade instead of hard-coded indices.
  The half-board edge offset was later measured in the STEP assembly
  (`BOARD_T / 2 + 0.45 mm`) and the frame documented as viewer-oriented.
- **Heartbeat**: the status LED blinks every second from a kernel timer,
  independent of every thread; it double-blinks while a driver is missing.
- **Non-blocking hardware**: drivers that do not answer are re-probed once a
  second and picked up when they appear; I²C transfers time out after 20 ms.

## 3. Hardware bring-up

The first power-up showed only one half lit. Debugged with the firmware's I²C
scan and multimeter measurements:

- Swapping halves showed the working half still worked in the other socket,
  pointing at the boards rather than the connectors.
- On the faulty side SCL sat at **~1.0 V** instead of 3.3 V with 2.2 kΩ
  pull-ups and no short to the LED pads: the driver was loading the line.
  **IC2 was reflowed** and all three controllers came up.
- Other early fixes: a boot that took 11 s (`V2_TIMING`), a missing RNG
  (timer-based test generator used, only for UDP ports), and the STM32G0's
  `FLASH_ACR.EMPTY` latch, which kept booting the ROM bootloader after the
  first programming. The OpenOCD runner now clears it after flashing.
- Logs over RTT: OpenOCD's HLA ST-LINK mode could not do RTT, so
  `scripts/rtt_log.py` reads it with pyOCD.

## 4. Touch pads

The MTCH102 sensitivity input (MTSA) is driven by the DAC, so the firmware
calibrates at boot: it sweeps from least to most sensitive until a pad fires
on its own, re-tests each hit, backs off a margin and verifies 2 s of quiet.
Pad 1 cycles effects, pad 2 toggles auto mode.

On the first board **IC4 never pulls its outputs low**, even with a finger
on a pad, so touch was disabled at first. A diagnostic build that sampled
both outputs across the whole MTSA range (0-3.3 V) then showed the pattern
on a second board: 0 % touched without a finger and 100 % with one, on both
pads and at every sensitivity, with no self-triggering at all. So the design
works and the first board's IC4 is faulty; touch is now enabled by default
(`CONFIG_RCTREE_TOUCH=y`).

## 5. USB network interface

Goal: total control and telemetry over USB without drivers.

- **USB Ethernet** with a minimal single-host **DHCP server** (no router/DNS
  advertised, so the computer keeps its internet route).
- **UDP services on `net_context` directly**: the BSD sockets layer and
  Zephyr's DHCP server did not fit in 128 KB (~17 KB saved).
- **Control (5577)**: one JSON object per datagram; effects, speed,
  brightness, power cap, colour correction, every pixel individually, frames,
  sensors, tones, melodies, volume, reboot, DFU. Telemetry by subscription.
- **DDP (4048)** for xLights/LedFx; `live.c` arbitrates between effects and
  network pixels and hands back after a timeout.
- **Audio (5578)**: 8 kHz unsigned 8-bit PCM into a ring buffer, played by
  TIM15 at a 64 kHz PWM carrier with the update interrupt at 8 kHz. Each
  datagram is answered with the buffer level so the host can pace itself.
- **Firmware update**: the `dfu` command sets a no-init magic word and
  reboots; early boot jumps to the **ROM USB DFU bootloader**. No MCUboot
  needed, no flash spent.
- **mcumgr/MCUboot were left out**: they need the sockets layer and room for
  two images. The pin-compatible STM32G0B1KE (512 KB) would allow both.

**ECM first, then NCM.** CDC-NCM is the class with built-in drivers on all
three OSes, but Zephyr 4.4's NCM class never brought the link up on macOS:
macOS selects data alternate 1, then 0, and waits for the network-connection
notification, which the class only sends at alternate 1. CDC-ECM was used
first (driverless on macOS and Linux, not Windows); see section 7 for the fix.

## 6. Control app

`software/app`, Python with **NiceGUI** (three.js + Quasar) in a pywebview
window. Python was chosen over Flutter so the app can share code and
libraries with the host tools (numpy audio analysis, pyusb DFU, yt-dlp,
ffmpeg).

- **3D digital twin**: `tools/build_twin.py` converts the Fusion 360 STEP
  assembly with cascadio + trimesh, drops copper layers, vias and lenses
  (1 M → 270 k triangles), makes the materials non-metallic (glTF defaults
  to metal, which rendered black without an environment map), sets a visible
  solder-mask colour, and matches each lens to its firmware pixel index with
  the Hungarian algorithm (worst offset < 3 mm).
- **Studio light rig** (`scene3d/studio.js`): hemisphere, key, fill and rim
  lights and a cyclorama floor, scaled by the room light from the VEML7700.
- **LEDs** (`scene3d/led.js`): an unlit core plus an additive glow sprite in
  the LED's real colour, mirrored from the tree's framebuffer ~8×/s.
- **Per-LED and global colour** with the iro.js circular wheel (vendored,
  MPL-2.0), intensity and white temperature.
- **Auto-brightness** with a self-illumination model: lux = ambient +
  k·(LED mA). `k` is measured by a calibration (dark frame vs lit frame) and
  refined online, so the tree does not chase its own light.
- **Music sync** from audio alone: 4 log-spaced bands with automatic gain,
  spectral-flux beat detection, effects that use the 3D geometry. LedFx was
  evaluated; it is a full application with its own server and UI and treats
  LEDs as a strip, so it was not embedded (it can still drive the tree over
  DDP).
- **Buzzer audio**: ffmpeg (bundled via imageio-ffmpeg) decodes any file or
  stream, yt-dlp resolves YouTube and web links, live input from a
  microphone or system audio. Output is paced by the tree's buffer reports.
- **Office**: Teams presence from Teams' own local log (no account, no API,
  no admin consent), notification flash, busy light, Pomodoro, countdown, CPU
  meter.
- **Network setup**: diagnostics per OS and a one-click fix (macOS DHCP on the
  "RCTree" network service, NetworkManager on Linux).
- The app binds to **127.0.0.1 only**: it controls hardware and must not be
  reachable from the LAN.

## 7. Second round: identity, NCM, audio, scene settings

- **One firmware for Windows, macOS and Linux**: Zephyr's NCM class was
  forked into the app (`app/src/usb/usbd_cdc_ncm_rct.c`,
  `CONFIG_USBD_CDC_NCM_CLASS=n`). Notifications now go out on the control
  interface's interrupt endpoint whenever the class is enabled, and the
  sequence restarts on every alternate change. macOS reaches link-up; the
  link survives re-enumeration.
- **Per-tree identity** (`tree_id.c`): a 24-bit hash of the 96-bit chip UID
  gives the tree id, MACs `02:52:54:<id>` (tree) / `02:52:48:<id>` (host
  side), and the subnet `10.77.N.0/24`. The app finds trees from the host's
  own interface list by that MAC prefix, without scanning any network, and
  shows a picker when more than one is connected. The CLI finds them too.
- **System audio without BlackHole** on macOS 14.2+: a Core Audio process
  tap of the system output wrapped in a private aggregate device and read
  with sounddevice. The tap is unmuted, so audio keeps playing on the
  speakers. macOS asks once for *System Audio Recording* permission; when
  run from a terminal, the terminal app needs that permission.
- **Louder buzzer**: PCM used only 0-50 % PWM duty; it now uses the full
  range (+6 dB) with a short envelope so the silence gate does not click.
  The app compresses and limits harder (*Loudness*: Normal / Loud / Max,
  measured −15 / −11 / −7 dBFS RMS on a mastered pop track).
- **Walk effect**: the last phase of the boot identify sequence, made a
  normal effect whose pace follows the speed setting.
- **Scene settings** in the app: studio light following the room light
  (range, lux for full) or fixed, LED glow strength and size, colour shown by
  dimmed LEDs, start view, turntable. Plus the auto-brightness lux point and
  editable favourite colours.
- **One-command launcher**: `dashboard.command` / `dashboard.bat` at the
  repository root.

## 8. RTC and schedule: the incident

The plan was an on/off schedule kept by the RTC on Y1: start the LSE with LL
code and a timeout (Zephyr's clock driver would wait forever without a
crystal), keep the schedule in the RTC backup registers, and fade the LEDs
with a master level in `led_ctrl`.

On hardware that build **stopped the system work queue at boot**: USB still
enumerated and answered control requests (the CPU was alive), but the NCM
"connected" notification, which is sent from the work queue, never went out,
so the link never came up and the app could not send `dfu`. A safer build
that started the clock 8 s after boot behaved the same, so the trigger was
not the LSE start itself. The cause was not found.

Recovery without SWD (the STLINK-V3 cannot drive SWD without the target's
3.3 V on VTref, which the cable did not carry):

1. `scripts/ncm_inject_dfu.py` claims the tree's NCM interfaces directly over
   USB (root on macOS), selects the data alternate itself and sends one NTB
   with an Ethernet/IPv4/UDP frame carrying `{"cmd":"dfu"}`. The control
   handler runs in the network receive path, not the work queue, so the tree
   answered and rebooted into the ROM DFU bootloader.
2. The last working firmware was flashed back over DFU.

The RTC/schedule code was taken out again. Lessons: anything new that runs
at boot should be tried with SWD available, and a fault capture with safe
mode (record the fault in no-init RAM, reboot, skip optional modules on the
next boot) is worth adding first.

## 9. Completing the app

- **Scenes**: a scene is either an effect with its speed, brightness and
  auto cycle, or a hand-set colour for every LED. Saved in
  `~/.rctree/settings.json`, recalled from the Control tab, the top bar or
  the tray; three starter scenes are included.
- **Offline preview** (`preview.py`): the firmware effects ported 1:1 (same
  8-bit HSV, `sin8`, palettes, timings, speed scaling, 15 s auto cycle), fed
  into the twin when no tree is connected. The effect, speed and auto cycle
  controls drive the preview.
- **Window / tray / server split** (`desktop.py`): NiceGUI runs headless in
  the main process, which owns everything stateful (tree link, music,
  Teams, timers). The pywebview window and the pystray icon run as child
  processes of the same executable (`--window`, `--tray`), because both
  want the main thread on macOS. They call a small local API that needs a
  random per-run token in a request header, which a web page cannot send
  cross-origin. Closing the window keeps the server; without a tray icon
  (e.g. a Linux desktop without indicator support) the last window closing
  quits the app. A second launch finds the running server (port and token
  in `~/.rctree/runtime.json`) and only asks it to open a window.
- **Auto-open on plug-in** comes from the discovery loop (no tree → tree);
  **start at login** writes a LaunchAgent, a `Run` registry value or an XDG
  autostart entry that starts `--background`.
- **Packaging** (`tools/build_app.py`): PyInstaller one-folder builds (the
  child processes start the same executable, so one-file would unpack it
  three times). On macOS the bundle gets `NSAudioCaptureUsageDescription`
  (without it the system audio tap only ever delivers silence) and
  `NSMicrophoneUsageDescription`, then an ad-hoc signature.
  `multiprocessing.freeze_support()` is needed in the frozen app: NiceGUI's
  imports start Python's resource tracker, which re-runs the executable and
  was otherwise treated as a second app launch. The icon is drawn in code
  (`icon.py`) for the tray, the `.icns` and the `.ico`.
- **CI** (`.github/workflows/app.yml`): builds and uploads all three
  platforms on every change to the app.

## 10. Boot jingle and the intermittent USB link

The buzzer now plays the opening of "Jingle Bells" (traditional) at every
boot, an octave up so it sits nearer the transducer's resonance.

Flashing it reproduced the "network link never comes up" symptom from
section 8, and this time it could be examined with the tree reachable over
USB:

- The tree was fine: after a host-side USB re-enumeration (libusb reset,
  no root needed) the link came up within 2 s and the uptime showed it had
  been running all along. So the firmware had not hung.
- The failure state: macOS's NCM driver is bound, the data interface stays
  at alternate 0, the link is "inactive".
- It is **not** specific to USB updates: plain software reboots fail too,
  about half the time. A re-enumeration fixes it every time, but only from a
  fresh process (from the process that had just driven the DFU bootloader it
  did not help, so the updater now also releases that device properly).
- Tried in firmware and reverted (no effect): a clean system reset when
  started by the bootloader's jump, and repeating the link announcement
  every second while the host stays at alternate 0.
- Fix in the app: a tree adapter that is present but silent for 5 s gets
  its USB re-enumerated by a helper process (`--usb-reset`), rate-limited;
  the updater does the same after flashing. Measured: back within 4-13 s
  after every reboot.

This also puts section 8 in a new light: the "stopped work queue" may well
have been this intermittent link problem rather than the clock code (the
evidence was the same symptom, and the reasoning that the work queue was
blocked came from the missing link notification). The clock code can be
retried with the app's recovery in place.

## 11. Teams presence that actually follows Teams

The first version tailed only the newest Teams log and took the first
presence entry per line. On a real machine that failed: new Teams rotates
its log every few minutes and writes presence only on change (so the newest
file usually had no presence at all, or just `PresenceUnknown` while
accounts load), and with three accounts signed in each entry lists all
three, unlabelled. Now the watcher looks back through rotated logs for the
last known state, follows every new file from its start, ignores
`PresenceUnknown`, and combines the accounts by priority (or follows one
chosen account). Teams' local meeting API (port 8124) was considered for
in-meeting/mute state but needs enabling and pairing in Teams.

## 12. Mobile app and phone remote control

One Flutter app for Android and iOS (`software/mobile`), with the same
controls as the dashboard, and remote control of a tree plugged into a
computer.

**USB-C on Android.** Android does not let an app use a USB network adapter:
even when the kernel has `cdc_ncm` and brings an interface up, apps cannot
route to it without system privileges. So the app claims the tree's NCM
interfaces itself (USB host API, `claimInterface(force)`), selects the data
interface's alternate setting 1 and speaks NCM in user space: NTB16 framing,
Ethernet, ARP replies for 10.77.N.2, IPv4/UDP. This is the same framing as
the raw-NCM recovery script (`ncm_inject_dfu.py`) that already worked on the
tree; the Dart encoder produces byte-identical frames (unit test), and the
descriptor parser is tested on the real tree's descriptors. The tree's id,
and so its subnet, comes from the NCM iMACAddress string. The Kotlin side
(`UsbBridge.kt`) only does permission, claiming, bulk and control transfers;
the protocol is in Dart. The same bridge drives the ROM bootloader, so
firmware updates (DfuSe, a port of `dfu.py`) work from Android too.

**USB-C on iOS.** No USB host API for apps, but iOS 17+ supports USB
Ethernet adapters, CDC-NCM included, so the tree's link and DHCP lease come up
as on a computer and the app uses ordinary UDP sockets. The direct link code
was tested against the tree from the Mac (`tool/live_test.dart`), which uses
the same path.

**Power.** A phone's USB-C port gives far less than a computer's. The app
caps the LED current at 400 mA on connect (the tree's own power limiter,
`power_limit`) and lowers it by 100 mA whenever the tree reports a brownout
reset. Checked on the tree: rainbow at full brightness asked for 643 mA and
was held at 399 mA.

**Remote control.** The desktop app gained `remote.py`: an HTTP API on the
LAN (port 5590), in its own thread with its own uvicorn server so the
dashboard stays on 127.0.0.1, advertised with Bonjour (python-zeroconf, only
LAN addresses, never the tree links). A phone pairs once with a 6-digit code
(5 minutes, 10 attempts) and gets a token; only its hash is stored, and
phones can be removed in *Settings › Phones*. Actions go to the same
functions the dashboard uses, so the dashboard, tray and phone stay in step.
Off until the user pairs a phone (opening a LAN port triggers firewall
prompts on Windows and macOS).

**Tested.** Android emulator (Android 15) paired with the desktop app and
controlled the real tree (effects, fill colour, piano tone, live pixels and
telemetry); the direct link logic, power cap, music sync (DDP stream) and
automatic reconnection were tested in the emulator against the real tree
through the developer address option. Not yet tested: the Android USB
path on a real phone, and the iOS app on a device (no Xcode here; CI builds
it unsigned).

## 13. Known issues and next steps

- **Mobile**: try the Android USB-C path and the iOS build on real phones;
  measure how much current common phones supply before raising the 400 mA
  default.

- **Touch**: IC4 on the first board needs checking/reflow (other boards work).
- **USB link-up on macOS** is intermittent (section 10); the app recovers
  it automatically. A USB trace (or SWD with RTT logs) is needed to find the
  firmware/host race.
- **RTC + schedule**: retry (section 10 suggests the earlier failure may not
  have been the clock code), ideally with SWD available. No VBAT pin on LQFP32, so the
  time needs setting by the app after every power-up.
- **macOS system audio permission**: granted per app; when running from
  source the terminal app needs it.
- **Windows**: NCM link-up and DFU (WinUSB/Zadig for the ROM bootloader)
  not yet tested on a Windows machine.
- **Packaged app**: not notarised (macOS asks on first open); Windows and
  Linux builds are produced by CI but not yet tried on real machines.
- **Settings persistence** on the tree (brightness, effect) across reboots.
- The VEML7700 sees the tree's own light; the app compensates, the firmware
  does not.

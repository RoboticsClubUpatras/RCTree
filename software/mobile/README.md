# RCTree mobile app

Control the tree from an Android phone or an iPhone/iPad, one Flutter app for
both. It reaches the tree in one of three ways:

| How | Android | iOS / iPadOS |
|---|---|---|
| **USB-C cable to the phone** | yes: the app speaks the tree's USB network protocol itself (user-space CDC-NCM over USB host) | yes: iOS 17+ uses the tree as a USB Ethernet adapter; the app talks to it over that network |
| **Wi-Fi, through the desktop app** the tree is plugged into | yes | yes |
| **Nothing connected** | the effects are previewed on the phone | same |

<p align="center">
  <img src="../../docs/images/mobile/1_lights.png" width="24%" alt="Lights">
  <img src="../../docs/images/mobile/3_colour_picker.png" width="24%" alt="Colour picker">
  <img src="../../docs/images/mobile/5_music.png" width="24%" alt="Music sync">
  <img src="../../docs/images/mobile/7_tree.png" width="24%" alt="Tree">
</p>

## Features

| Tab | What it does |
|---|---|
| **Lights** | Every effect, previous/next, auto cycle, brightness, speed; favourite colours and a colour wheel for the whole tree, or **paint single LEDs** by tapping them on the 3D tree; scenes (save and recall a look, long-press to keep one on the tree for power-up) |
| **Music** | Music sync. On USB the phone listens with its microphone (the desktop app's analysis and effects, ported: 4 bands with auto gain, beat detection, spectrum / pulse / fountain / spin / sparkle). Through a computer, it switches the computer's own system-audio music sync |
| **Sound** | Buzzer volume, a one-octave piano, melodies |
| **Tree** | Live LED current, chip temperature, light, frame rate, uptime, firmware; the LED current limit while the phone powers the tree; Microsoft Teams status light (through a computer); identify, restart; **firmware update over USB-C** (Android) |

The 3D tree at the top shows what the real tree shows (its live pixels), turns
slowly and can be turned by dragging.

**Power-up scene.** Long-press a scene in *Lights* and choose **Save to
tree**: the tree keeps it in its own flash and shows it every time it powers
up, with no phone or computer. A chip icon marks the scene the tree holds;
the line under the scenes says what the tree starts with, and **Reset**
brings back the default (slow candy cane, 20 %). This works over USB-C and
through the desktop app (then it saves one of the computer's scenes). Trees
with older firmware do not offer it: update the firmware first.

## Connecting over USB-C

**Android** (any phone with USB host / OTG, Android 7+): plug the tree in.
Android asks whether to open RCTree; tick *always* and the app starts by
itself next time. It then claims the tree's USB interfaces, selects the NCM
data setting and exchanges Ethernet frames with it directly: the phone takes
the computer's address on the tree's subnet (10.77.N.2), answers the tree's
ARP requests and sends UDP to 10.77.N.1. The tree's identity (and so its
subnet) comes from the MAC address string in its USB descriptors. No root,
no driver, and the phone's own network is untouched.

**iPhone / iPad** (USB-C, iOS 17 or later): plug the tree in and unlock the
phone; it shows up as *Ethernet* in Settings and gets 10.77.N.2 from the
tree's DHCP server. The app finds the interface and talks to 10.77.N.1.
iOS gives apps no USB access of their own, so firmware updates are done from
Android or the desktop app.

### Problems handled by the app

| Problem | What the app does |
|---|---|
| The phone powers the tree; too much LED current can brown it out or make the phone cut the port | On connect the LED current is capped at 400 mA (adjustable 150-900 mA in *Tree*). If the tree reports a brownout reset, the cap is lowered by 100 mA and you are told |
| USB permission (Android) | Asked once; opening the app from the plug-in prompt grants it automatically. If refused, a banner offers to ask again |
| A kernel driver already bound the tree (some Android phones have `cdc_ncm`) | The interfaces are claimed with force, which detaches it |
| The tree is still booting, was re-plugged or rebooted | The link is watched every second (info, telemetry subscription, ping); after 8 s of silence the USB link is closed and opened again |
| Unplugged | Detected immediately (USB detach), the app falls back to the preview and reconnects when it comes back |
| The tree is stuck in its firmware update mode (interrupted update) | Detected (USB 0483:df11); a banner offers to install the firmware (Android) |
| No device appears (Android) | Help in *Connect*: data cable vs charge-only, OTG switch on some phones, plug orientation |
| iOS Local Network permission refused | The tree is seen but silent: the banner says where to allow it |
| Wi-Fi stays usable | The tree advertises no router or DNS, so the phone keeps its internet connection |

## Remote control through the desktop app

The desktop app (from this repository) advertises itself on the local network
with Bonjour (`_rctree._tcp`) once phones are allowed:

1. On the computer: *Settings › Phones › Pair a phone*. A 6-digit code is
   shown for 5 minutes.
2. In the app: *Connect*, tap the computer, enter the code.

The phone keeps its own token (only a hash is stored on the computer, and it
can be removed there any time). Everything the dashboard does is available:
effects, colours, painting LEDs, scenes (the computer's, including saving
one on the tree for power-up), music sync of the
computer's own audio, Teams status, buzzer. Firmware updates and the
computer's local settings are not exposed. If the phone does not find the
computer (some networks block multicast), use *Add address* with the
computer's IP address (port 5590).

## Building

Needs [Flutter](https://flutter.dev) (stable) and, for Android, the Android
SDK; for iOS, Xcode.

```bash
cd software/mobile
flutter pub get
flutter run                 # on a connected phone or emulator
flutter build apk           # Android
flutter build ios           # iOS (sign in Xcode)
flutter test                # protocol, NCM framing and audio analysis tests
```

GitHub Actions (`.github/workflows/mobile.yml`) builds `RCTree-android.apk`
and an unsigned iOS app (`RCTree-ios-unsigned.ipa`) on every change; both are
attached to the [releases](https://github.com/RoboticsClubUpatras/RCTree/releases).

## Installing on an iPhone without Xcode

The `.ipa` is unsigned; iOS installs it once it is signed with an Apple ID.
[Sideloadly](https://sideloadly.io) (macOS or Windows, ~100 MB) does both:

1. Connect the iPhone with a cable, unlock it and tap *Trust This Computer*.
2. In Sideloadly, drop in `RCTree-ios-unsigned.ipa`, enter your Apple ID,
   press *Start*.
3. On the iPhone: *Settings › General › VPN & Device Management* › your Apple
   ID › *Trust*, and *Settings › Privacy & Security › Developer Mode* › on
   (restart).
4. Open RCTree and allow *Local Network*.

With a free Apple ID the app has to be re-signed every 7 days (run Sideloadly
again, settings are kept). A paid Apple Developer account removes that and
allows TestFlight.

The firmware offered for updates is `assets/firmware/rctree-firmware.bin`
(replace it with a newer `zephyr.bin`; the app reads the version from it).

Developer option: `flutter run --dart-define=RCTREE_HOST=10.77.48.1` makes
the app talk to a tree at that address over the network instead of USB
(handy in the Android emulator while the tree is plugged into the computer).
`dart run tool/live_test.dart` checks the direct link against a real tree from
the computer.

## Layout

```
lib/
  main.dart               app, theme
  core/
    controller.dart       state and actions for every way of reaching the tree
    link.dart             JSON control + DDP over UDP (iOS USB Ethernet, network)
    ncm.dart              user-space CDC-NCM, Ethernet, ARP, IPv4/UDP (Android)
    usb_link.dart         the tree over Android USB host
    usb_bridge.dart       Dart side of the Android USB bridge
    dfu.dart              STM32 ROM bootloader (DfuSe) firmware update
    remote.dart           desktop app: Bonjour discovery, pairing, HTTP API
    music.dart            microphone music sync (FFT, bands, beats, effects)
    preview.dart          the firmware's effects, for the offline preview
    geometry.dart         LED positions (assets/leds.json)
  ui/                     home + tabs, connect sheet, 3D tree, colour wheel
android/app/src/main/kotlin/.../UsbBridge.kt   USB host: permission, claim, bulk/control
test/                     NCM framing (byte-identical to the Python reference), audio
```

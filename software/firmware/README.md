# RCTree firmware (Zephyr)

Firmware for the RCTree PCB Christmas tree: STM32G0B1KBT3 main board plus two
half boards. Zephyr v4.4, freestanding application, built against an existing
Zephyr workspace.

## Hardware summary (from the KiCad files)

| Function | Part | MCU pins / bus |
|---|---|---|
| LED driver, main board (12 RGB LEDs) | IS31FL3246 @0x33, R_ISET 4.7k | I2C1 PB6/PB9 |
| LED driver, right half (8 RGB LEDs) | IS31FL3246 @0x33 on J4 | I2C2 PA9/PA10 |
| LED driver, left half (8 RGB LEDs) | IS31FL3246 @0x33 on J5 | I2C3 PA7/PB4 |
| Status LED D1 | active high | PA15 |
| Buzzer LS1 via Q1 | PWM | TIM15_CH1 PA2 |
| Touch MTCH102 (TS1/TS2) | outputs, active low | PB8 / PB7, sensitivity DAC1_OUT2 PA5 |
| IMU LSM6DSV80X | SPI | SPI1 PA1/PA6/PB5, CS PB0, INT PB3/PB2 |
| Ambient light VEML7700 / env. BME688 | I2C | I2C1 (0x10 / 0x76) |
| SPI header J6 | | SPI2 PA0/PA3/PA4, CS PB1 |
| Spare GPIO J3 | | PC6, PA8 |
| USB-C (FS device, crystal-less) | | PA11/PA12, HSI48+CRS |
| SWD | J1 (JST-SH 5p) / J2 (Cortex 10p) | PA13/PA14, NRST |

LEDs: Würth 150120M183000, 1206 RGB, common anode on +5 V (USB VBUS).
Full scale is 16.1 mA per colour (R_ISET 4.7k), so all 28 LEDs at full white
draw about 1.36 A. The firmware caps the estimated LED current at
`CONFIG_LED_CTRL_POWER_LIMIT_MA` (900 mA) by scaling the frame down.

## Layout

```
firmware/                     Zephyr module (zephyr/module.yml)
├── boards/rctree/rctree/     board definition: DTS, defconfig, OpenOCD config
├── dts/bindings/             issi,is31fl3246, rctree,pwm-buzzer
├── drivers/led/is31fl3246.c  LED driver: Zephyr LED API + 10-bit extended API
├── include/                  public headers (drivers/, led_ctrl/, led_fx/)
├── lib/led_ctrl/             generic pixel layer: framebuffer, gamma,
│                             brightness, colour correction, power limit
├── lib/led_fx/               effect engine: thread, playlist, pause/resume
├── geometry/                 generated LED map: JSON, CSV, SVG preview
├── scripts/
│   ├── env.sh                points west at ~/zephyr and the SDK
│   ├── gen_led_geometry.py   KiCad PCBs -> geometry/ + app/src/generated/
│   ├── rctree.py             host tool: control, telemetry, DDP, audio, DFU
│   └── rtt.sh / rtt_log.py   show log output over the ST-LINK
├── PROTOCOL.md               network protocol reference
└── app/                      the application
    └── src/
        ├── main.c            init + stats loop
        ├── heartbeat.c       status LED flash every second (timer/ISR driven)
        ├── leds.c            binds the LED map to the three drivers
        ├── live.c            network pixel control vs. effects arbitration
        ├── usb_net.c         USB Ethernet (CDC-NCM) + IPv4 address
        ├── usb/usbd_cdc_ncm_rct.c  fork of Zephyr's NCM class (macOS link-up, UID MACs)
        ├── tree_id.c         per-tree id, MACs and subnet from the chip UID
        ├── net/              UDP services: DHCP, control/telemetry, DDP, audio
        ├── sensors.c         VEML7700, MCU temp/VDDA; BME688/IMU when fitted
        ├── buzzer.c          TIM15: tones, note sequences, 8 kHz PCM
        ├── dfu.c             reboot into the ROM USB DFU bootloader
        ├── touch.c, ui.c     touch pads (see below)
        ├── effects/          one file per effect, self-registering
        └── generated/        rctree_led_map.[ch] (do not edit)
```

The layers are kept separate so other modules plug in without touching the
LED code:

```
 effects / network (ctrl, DDP) / touch ...
          │  led_fx_select(), led_fx_next(), led_fx_pause() ...
          ▼
 led_fx  (effect thread, 50 fps)
          │  led_ctrl_set(i, rgb) ...  led_ctrl_show()
          ▼
 led_ctrl (framebuffer → colour corr. → brightness → gamma → power cap)
          │  only changed channel ranges are written
          ▼
 is31fl3246 driver ×3  (I2C1 / I2C2 / I2C3)
```

Network pixel control goes through `live.c`: `live_claim()` pauses the
effects, `live_show()` pushes frames, `live_release()` (or a timeout for DDP)
hands back.

## USB network link

Plug the tree into a computer: it appears as a USB Ethernet adapter
(CDC-NCM, driverless on Windows 10+, macOS and Linux). Each tree derives an
id, MACs and a subnet from the chip UID: it is 10.77.N.1 and leases
10.77.N.2 to the computer (no router/DNS, so internet access is
unaffected), so several trees can share one computer. See PROTOCOL.md.

| UDP port | Service |
|---|---|
| 5577 | JSON control + telemetry: modes, settings, per-pixel control, geometry, sound, reboot, DFU |
| 4048 | DDP pixel stream (xLights, LedFx, ...) |
| 5578 | 8 kHz PCM audio for the buzzer |

See [PROTOCOL.md](PROTOCOL.md). Host tool examples:

```bash
python3 scripts/rctree.py status
```

```bash
python3 scripts/rctree.py watch
```

```bash
python3 scripts/rctree.py effect rainbow
```

```bash
python3 scripts/rctree.py ddp-demo -s 20
```

```bash
python3 scripts/rctree.py play some.wav
```

Firmware update over USB (needs `dfu-util`): the tree reboots into the
STM32's ROM USB DFU bootloader and is flashed from there.

```bash
python3 scripts/rctree.py dfu build/zephyr/zephyr.bin
```

### Flash budget (128 KB)

The STM32G0B1KB is full: ~108 KB used. To make USB networking fit:

- No BSD sockets layer and no Zephyr DHCP server: UDP services use
  `net_context` directly (`net/udp_svc.c`) and a ~1 KB single-host DHCP
  server (`net/dhcp_srv.c`). Saves ~17 KB.
- Gamma table generated at build time (no `powf`/soft-float).
- Own minimal VEML7700 and ADC code instead of the sensor subsystem.
- **No mcumgr / MCUboot**: mcumgr needs the sockets layer plus ~10 KB, and
  MCUboot needs room for two images. Reset/info/stats are in the control
  protocol; firmware updates use the ROM DFU bootloader (zero flash). On the
  pin-compatible STM32G0B1KE (512 KB) both could be added.
- CDC-NCM through a fork of Zephyr 4.4's class (`app/src/usb`,
  `CONFIG_USBD_CDC_NCM_CLASS=n`): upstream only sends the link
  notifications while the data interface is at alternate 1, but macOS
  selects 1, then 0, and waits for them there, so the link never came up.
  The fork notifies whenever the class is enabled and sets both MACs from
  the chip UID. (CDC-ECM works on macOS/Linux but has no Windows driver.)
- The G0B1 has no hardware RNG; the timer-based test generator is used, only
  for UDP source ports (nothing security relevant).

## LED geometry

`scripts/gen_led_geometry.py` reads both `.kicad_pcb` files and takes the
LED footprint position, copper side, and the driver output on each cathode
pad. It writes:

- `geometry/rctree_leds.json` / `.csv`: index, name, controller, OUT channels,
  3D position, facing direction, azimuth, height, tier, blade
- `geometry/rctree_leds.svg`: oblique + top view with pixel indices
- `app/src/generated/rctree_led_map.[ch]`: the C table and named indices
  (`RCTREE_PX_MAIN_LED1`, `RCTREE_PX_RIGHT_LED11`, ...)

Coordinate frame (mm): origin on the tree axis at the bottom edge of the main
board, +Z up, +X right as seen from the main board front (F.Cu), +Y out of the
main board front. The tree has four blades: main right (0°), right half on J4
(90°), main left (180°), left half on J5 (270°). Pixels are ordered top tier
first, then counter-clockwise seen from above.

Re-run the script after any PCB change:

```bash
python3 scripts/gen_led_geometry.py
```

Half boards are assumed upright (tip up): the right half (+Y) then has its
F.Cu side facing +X and the left half (-Y), being the same board turned
around, facing -X (`HALF_FCU_FACES` in the script). The identify sequence
(below) lights everything facing +X yellow to check this.

## Build

```bash
source scripts/env.sh
```

```bash
west build -b rctree -d build app
```

## Flash many trees over USB (no debugger)

Build, then plug trees in one or several at a time; each is switched to its
ROM bootloader, flashed, verified and checked to come back with the new
version (trees already on it are skipped, saved scenes are kept):

```bash
../app/.venv/bin/python ../app/tools/flash_trees.py build/zephyr/zephyr.bin
```

## Flash and logs (ST-LINK on J1 or J2)

OpenOCD is the default runner (`brew install open-ocd`). After programming,
the runner clears FLASH_ACR.EMPTY: a factory-blank STM32G0 latches "flash
empty" at power-on and would otherwise keep booting the ROM bootloader until
the next power cycle.

```bash
west flash -d build
```

```bash
scripts/rtt.sh
```

`scripts/rtt.sh` runs `scripts/rtt_log.py` (pyOCD, no terminal needed):
`scripts/rtt.sh --reset -t 30` resets the board and logs for 30 s.

## Behaviour

- Status LED D1 flashes briefly once per second from a kernel timer, from
  before `main()` and regardless of the other threads. It double-flashes
  while any LED controller is missing.
- Missing hardware never blocks: an LED controller that does not answer
  (half unplugged, chip not responding) is re-probed once per second and
  picked up automatically when it appears (hot-plug); its pixels stay dark
  meanwhile. I2C transfers time out after 20 ms. The boot log contains an
  I2C scan of all three buses.
- BME688 and the IMU are DNP: disabled in the devicetree, reported as
  `present: false` in telemetry. Set their nodes to `okay` and enable
  `CONFIG_SENSOR` when fitted; `sensors.c` then reads them.
- At boot the buzzer plays the opening of "Jingle Bells" (~3 s,
  `CONFIG_RCTREE_BOOT_JINGLE`, on by default).
- After power-up the tree shows a slow candy cane (one turn every 6 s,
  `CONFIG_RCTREE_DEFAULT_EFFECT`) with auto mode off, at brightness 128/255
  (50 %, `CONFIG_LED_CTRL_DEFAULT_BRIGHTNESS`), unless a scene was saved on
  it: the `save` command (PROTOCOL.md, *Power-up scene*) keeps the current
  effect with its speed and auto mode, or the live pixels, plus brightness
  and colour correction, in the last 2 KB flash page (`scene_partition` in
  the board DTS, outside the image so DFU leaves it alone). `forget` brings
  the default back. The other effects are
  chosen from the app or the touch pads: cascade, rainbow,
  spin, twinkle, candy, breathe, walk (one LED at a time in white, index
  order; the speed setting sets the pace, 100 % = 8 LEDs/s). Auto mode
  (from the app) cycles through them every 15 s.
- The `identify` sequence (~12 s) runs from the app's *Identify LEDs*, or at
  every boot with `CONFIG_RCTREE_BOOT_IDENTIFY=y`: boards (main red, right
  half green, left half blue), facing direction (+Y cyan, +X yellow), tiers
  (top white, then red, green, blue), then a walk through the pixel indices.
- Buzzer audio (UDP 5578) sets the 64 kHz PWM duty directly over the full
  0-100 % range; 50 ms of silence fades the output fully off (no hum).

## Touch pads

`app/src/touch.c` + `app/src/ui.c` (`CONFIG_RCTREE_TOUCH=y`, on by default):

- At boot the MTCH102 sensitivity (MTSA, driven by DAC1_OUT2 / PA5;
  3.3 V = least, 0 V = most sensitive) is swept from least to most
  sensitive, coarse then fine, until a pad fires on its own. Each hit is
  re-tested so a hand during boot is not taken as noise. The final level is
  that point plus `CONFIG_RCTREE_TOUCH_CAL_MARGIN_STEPS`, verified quiet for
  2 s. Takes ~6 s; touches are ignored until then.
- TS1 (front) = next effect, TS2 (back) = toggle auto mode with a green (on) /
  red (off) double flash. `CONFIG_RCTREE_TOUCH_SWAP_PADS` swaps them.
- A "press" longer than 7 s is treated as a false trigger and lowers the
  sensitivity one step (the MTCH102 itself releases after 10 s).

Status: tested on a second board: each pad reads touched 100 % of the time
with a finger on it and 0 % without, across the whole MTSA range (0-3.3 V).
The pads never self-trigger, so calibration settles at its fallback (about
0.15 V). On the first board IC4 never pulls MTO0/MTO1 low, even with a
finger on a pad: a fault on that board (check IC4 orientation and soldering,
VDD/MTPM = 3.3 V, and that pin 7 drops when TS1 is touched).

## Adding an effect

Create `app/src/effects/fx_<name>.c`:

```c
#include "fx_common.h"

static void render(struct led_fx_ctx *ctx)
{
	FX_FOREACH_PIXEL(i, p, ctx) {
		/* p->height, p->azimuth, p->tier, p->x/y/z ... */
		led_ctrl_set(i, led_hsv(p->height + ctx->t_ms / 10, 255, 255));
	}
}

LED_FX_DEFINE(fx_80_myeffect, "myeffect", NULL, render, NULL, 0, false);
```

The id (`fx_70_...`) sets the playlist position; no other file needs changing.

## Recovery without a debugger

If a build ever leaves the tree enumerated on USB but with its network link
down (so the app cannot send `dfu`), `scripts/ncm_inject_dfu.py` speaks
CDC-NCM to the tree directly over USB and sends `{"cmd":"dfu"}` to its
control port; the tree then reboots into the ROM DFU bootloader. macOS needs
root to detach its NCM driver:

```bash
sudo ../app/.venv/bin/python scripts/ncm_inject_dfu.py
```

Then flash with the app (*Settings → Firmware*) or `dfu-util`.
`scripts/ncm_root_helper.py` relays arbitrary control requests the same way
(for debugging a tree whose link is down).

Note that an STLINK-V3 needs the target's 3.3 V on its VTref pin to drive
SWD at all (it reads ~0 V without it and cannot connect).

## Not done yet / notes

- **USB link-up is intermittent on macOS**: after a boot the host sometimes
  waits at NCM data alternate 0 and the link stays inactive (about half of
  the boots in testing, plain reboots and USB updates alike). Re-enumerating
  the tree's USB from the host fixes it every time; the app does this on its
  own when a tree adapter is present but the tree stays silent (manually:
  `python -m rctree_app --usb-reset`, or unplug and replug). Repeating the
  link announcement while at alternate 0 did not help; needs a USB trace.

- RTC + on/off schedule: a first version (LSE on Y1 started with a timeout,
  schedule in the RTC backup registers) left the USB link down after boot
  and was reverted; that may have been the intermittent link-up issue
  above rather than the clock code; it will be
  redone with SWD debugging available. The LQFP32
  package has no VBAT pin, so the time is lost on power-off either way.
- LSE crystal (Y1) is left disabled in the DTS until it is verified on
  hardware: Zephyr's clock driver waits forever for LSERDY.
- The SPI header (J6) is described in the devicetree but not used yet.
- The VEML7700 lux reading includes light from the tree's own LEDs.
- Only the power-up scene is persisted (see above); other settings such as
  the power limit and buzzer volume reset at every reboot.

# RCTree network protocol (v1)

Plug the tree into a computer with USB-C: it appears as a USB Ethernet
adapter ("RCTree PCB Christmas Tree", CDC-NCM: driverless on Windows 10+,
macOS and Linux). Every tree has its own identity from the chip UID, so
several can be connected at once:

| | |
|---|---|
| tree id | 6 hex digits, e.g. `0eacbf` (`info` → `tree_id`, `name`) |
| tree address | **10.77.N.1** (N = 1..254 from the tree id) |
| computer address | **10.77.N.2**, leased by the tree's DHCP server |
| MAC, tree side / computer side | `02:52:54:<id>` / `02:52:48:<id>` |

To find trees, look for local interfaces with a `02:52:48:…` MAC (or an
address 10.77.N.2): the tree is .1 on the same subnet. No router or DNS
is advertised, so the computer keeps its normal internet connection.

| Port (UDP) | Service | Format |
|---|---|---|
| 5577 | Control + telemetry | one JSON object per datagram |
| 4048 | Pixel stream | [DDP](http://www.3waylabs.com/ddp/) (xLights, LedFx, ...) |
| 5578 | Audio for the buzzer | binary PCM, see below |
| 67 | DHCP server | standard |

The reference client is `scripts/rctree.py` (Python 3, standard library only).

```bash
python3 scripts/rctree.py status
```

```bash
echo '{"cmd":"next"}' | nc -u -w1 10.77.48.1 5577     # your tree's address
```

## Control (UDP 5577)

Request: `{"cmd":"<name>", ...arguments, "id":<optional int>}`
Reply: `{"ok":true,"cmd":"<name>","id":<echoed>, ...fields}` or
`{"ok":false,"cmd":"<name>","err":"<reason>"}`.
Strings never need escaping (names, hex colours, note lists). Requests up to
1023 bytes.

### Device

| cmd | arguments | reply fields |
|---|---|---|
| `ping` | | `uptime_ms` |
| `info` | | `tree_id`, `name`, `ip`, `host_ip`, `fw`, `proto`, `board`, `uid`, `leds`, `controllers`, `tiers`, `blades`, `ports`, `pcm_rate`, `led_hw_max_ma` |
| `status` | | all telemetry fields (below) |
| `subscribe` | `period_ms` (100..60000, default 1000) | `period_ms`, `lease_ms` |
| `unsubscribe` | | |
| `reboot` | | (reboots after replying) |
| `dfu` | | `usb`, `hint`; reboots into the ROM USB DFU bootloader |

`subscribe` makes the tree send `{"t":"telemetry", ...}` datagrams to the
sender's address and port every `period_ms`. The lease lasts 60 s: send
`subscribe` again (e.g. every 20 s) to keep it. Up to 2 subscribers.

### Effects (modes)

| cmd | arguments | notes |
|---|---|---|
| `effects` | | `current`, `auto`, `effects: [{i, name, hidden?}]` |
| `effect` | `name` or `i` | selects it; ends any live pixel control |
| `next` / `prev` | | next/previous non-hidden effect |
| `auto` | `on` (bool) | playlist auto-advance |
| `speed` | `percent` 1..1000 | animation speed |
| `identify` | `ms` (default 12000) | plays the geometry check sequence once |

Effects: cascade, rainbow, spin, twinkle, candy, breathe, walk (+ hidden
identify, flash). New effects in `app/src/effects/` appear here automatically.

### Pixels (live control)

Colours are `"rrggbb"` hex. Writing pixels pauses the effects until
`resume` (or until an `effect`/`next`/`prev` command).

| cmd | arguments |
|---|---|
| `fill` | `rgb` |
| `pixel` | `i`, `rgb` |
| `pixels` | `start` (default 0), `rgb`: concatenated `"rrggbbrrggbb..."` |
| `get_pixels` | → `rgb`: all pixels concatenated |
| `resume` | back to effects |
| `brightness` | `value` 0..255 (global, applied after gamma) |
| `power_limit` | `ma` 50..1500 (total LED current cap, default 900) |
| `color_correction` | `r`, `g`, `b` 0..255 (white balance) |

### Power-up scene

The tree can keep one scene in its last flash page (2 KB, kept by firmware
updates) and shows it at power-up instead of the default (slow candy cane,
brightness 128 = 50 %).

| cmd | arguments | notes |
|---|---|---|
| `save` | | keeps what the tree shows now: the current effect with its speed and `auto`, or the live pixels if `fill`/`pixel`/`pixels` are active; plus brightness and colour correction |
| `saved` | | `saved` (bool) and, if true, the scene fields below |
| `forget` | | back to the default at the next power-up |

`save` and `saved` also reply with `saved` and with `slots_used` and `slots`
(records in the page; it is erased and rewritten when full); `forget`
replies `saved: false`. Scene fields: `kind` (`effect` or
`colours`), `brightness`, `cc: [r,g,b]`, then for an effect `effect`,
`speed`, `auto`, or for colours `rgb` (all pixels concatenated).

Errors: `a DDP stream cannot be saved` (a DDP sender owns the pixels),
`this effect cannot be saved` (a hidden effect), `flash write failed`.
Firmware without these commands answers `save` with an error, so apps check
`saved` first.

### Geometry

`geometry` with `offset`, `count` (max 6 per reply) → `total` and
`pixels: [{i, name, ctrl, ch:[r,g,b], pos:[x,y,z], n:[nx,ny,nz], az, h, tier, blade}]`.

- `pos` in mm: origin on the tree axis at the bottom of the main board,
  +Z up, +X right seen from the main board front, +Y out of the front.
- `n` facing direction, `az` direction the LED lights (deg, 0 = +X, 90 = +Y),
  `h` height 0..255, `tier` 0 = top, `blade` 0..3 (main right, right half,
  main left, left half).

The same table is in `geometry/rctree_leds.json`. Pixel index = DDP pixel
order = `pixels` order.

### Sound

| cmd | arguments |
|---|---|
| `tone` | `freq` Hz (0 = silence), `ms` (0 = until stopped) |
| `notes` | `seq`: `"freq:ms,freq:ms,..."` (up to 64, freq 0 = rest) |
| `volume` | `value` 0..100 (default 50) |
| `stop_sound` | |

### Telemetry fields

```json
{
  "uptime_ms": 30188, "reset": "power-on|pin|software|watchdog|brownout|other",
  "leds": {"effect": "rainbow", "effect_i": 2, "auto": true, "paused": false,
           "live": "none|ctrl|ddp", "brightness": 255, "fps": 49.9,
           "current_ma": 638, "current_raw_ma": 638, "power_limit_ma": 900,
           "power_scale": 1024, "frames": 1509, "writes": 2697, "i2c_errors": 0,
           "controllers": [true, true, true]},
  "mcu":   {"ok": true, "temp_c": 29.5, "vdda_mv": 3313},
  "light": {"present": true, "ok": true, "lux": 953.09, "raw": 14183, "gain": "1"},
  "env":   {"present": false},
  "imu":   {"present": false},
  "touch": {"enabled": false},
  "audio": {"playing": false, "pcm": false, "volume": 50, "buffered": 0,
            "capacity": 4096, "underruns": 0, "overruns": 0},
  "net":   {"usb": true, "dhcp_leases": 1, "ctrl_rx": 4, "ddp_packets": 0,
            "ddp_frames": 0, "audio_packets": 0}
}
```

- `current_ma` is the *estimated* LED current after the power cap,
  `current_raw_ma` before it; `power_scale` 1024 = no scaling.
- `controllers`: main board, right half (J4), left half (J5) online.
- `light.lux` includes light from the tree's own LEDs.
- `env` (BME688) and `imu` (LSM6DSV80X) are not fitted on this build
  (`present: false`). When fitted and enabled in the devicetree (with
  `CONFIG_SENSOR=y`) they add `temp_c`, `press_pa`, `hum_pct`, `gas_ohm`
  and `accel_mg`, `gyro_mdps`.

## Pixels via DDP (UDP 4048)

Standard DDP, RGB 8 bit, destination ID 1. The byte `offset` maps to pixel
`offset / 3` in the order above; a frame is shown on the PUSH flag. While
frames arrive the effects pause; 2.5 s after the last frame they resume.
A DDP status query (ID 250) is answered with `{"status":{...}}`.

Header (10 bytes): `0x41` (v1 + push), seq, `0x0B` (RGB8), `0x01`,
offset (u32 BE), length (u16 BE), then the RGB bytes.

## Audio (UDP 5578)

Datagram: `0x50` `0x01` `seq(u16 BE)` + unsigned 8-bit mono samples at
8000 Hz (128 = silence), up to 1456 samples per datagram.

Each datagram is answered with 6 bytes: `0x70` `0x00`
`buffered(u16 BE)` `free(u16 BE)` (samples). Keep `buffered` around
1000-2000 (125-250 ms). Playback starts at 50 ms buffered and stops by itself
100 ms after the data runs out (the last of which counts as one underrun).
The buffer holds 4096 samples (512 ms).

Samples set the 64 kHz PWM duty directly: 0..255 → 0..100 % × volume.
Send audio that is already band-limited (~300-3600 Hz) and compressed;
the transducer is loud only for dense signals. 50 ms of near-silence
(128 ± 2) fades the output to fully off (no DC through the coil).

## Firmware update over USB

`dfu` reboots the tree into the STM32's ROM bootloader (USB 0483:df11,
"DFU in FS Mode"). Then:

```bash
dfu-util -a 0 -d 0483:df11 -s 0x08000000:leave -D build/zephyr/zephyr.bin
```

or both steps at once:

```bash
python3 scripts/rctree.py dfu build/zephyr/zephyr.bin
```

If an update is interrupted and the tree no longer boots, recover with an
ST-LINK on the SWD connector (`west flash`).

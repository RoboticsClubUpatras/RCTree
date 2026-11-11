#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Generate the RCTree LED geometry / channel map from the KiCad PCB files.

Sources (read-only):
  electronics/RCTree/RCTree.kicad_pcb               main board, 12 LEDs, IS31FL3246 #1
  electronics/RCTree_Halves/RCTree_Halves.kicad_pcb half board,  8 LEDs, built twice

Everything the firmware needs is taken from the PCB: LED footprint position,
copper side, and the net on each LED cathode pad (Net-(IC2-OUTn_..)), which
gives the driver channel for R/G/B.

Outputs:
  geometry/rctree_leds.json              full table (for tools, previews, host apps)
  geometry/rctree_leds.csv               same, spreadsheet friendly
  geometry/rctree_leds.svg               front + top view with pixel indices
  app/src/generated/rctree_led_map.h     C declarations, named pixel indices
  app/src/generated/rctree_led_map.c     C table (struct led_pixel_info[])

Tree coordinate frame (all mm; viewer-oriented, i.e. left-handed):
  origin  on the tree axis, at the bottom edge of the main board
  +Z      up (towards the tip)
  +X      to the right when looking at the main board's front (F.Cu) side
  +Y      out of the main board's front (F.Cu) face, towards the viewer

The tree is four vertical "blades" around the Z axis:
  blade 0  main board, right half   (points to +X,   0 deg)
  blade 1  right half board, on J4  (points to +Y,  90 deg)  I2C2
  blade 2  main board, left half    (points to -X, 180 deg)
  blade 3  left half board, on J5   (points to -Y, 270 deg)  I2C3

Every LED is a top-emitting 1206 RGB on one face of a blade. The angle an LED
lights is the bisector of its blade direction and its face normal, so every
LED falls into one of four 90-degree quadrants (45, 135, 225, 315 deg).

Re-run after any PCB change:
  python3 scripts/gen_led_geometry.py
"""

import csv
import json
import math
import re
import sys
from pathlib import Path

FW_DIR = Path(__file__).resolve().parent.parent
REPO = FW_DIR.parent.parent
MAIN_PCB = REPO / "electronics/RCTree/RCTree.kicad_pcb"
HALF_PCB = REPO / "electronics/RCTree_Halves/RCTree_Halves.kicad_pcb"

# --- mechanical assumptions ---------------------------------------------------
AXIS_X = 145.5            # tree axis in both PCB files (tip, J4/J5, half mating edge)
BASE_Y = None             # bottom edge of main board, read from Edge.Cuts
BOARD_T = 1.6             # PCB thickness
# Distance from the main board mid-plane to the half board's mating edge
# (PCB x = AXIS_X in the half file). Measured in the mechanical assembly
# (Tree_Assy.step): the edge sits 0.45 mm proud of the main board surface.
HALF_EDGE_OFFSET = BOARD_T / 2 + 0.45
# Which way each half board's F.Cu side faces once plugged in upright (tip up).
# The half PCB maps x -> distance from the axis, y -> down, so an upright half
# extending to +Y has F.Cu facing +X, and the identical board extending to -Y
# (turned 180 deg about the vertical axis) has F.Cu facing -X.
HALF_FCU_FACES = {"RIGHT": +1, "LEFT": -1}

LED_LIB = "150120M183000"  # Wurth WL-SFCW 1206 RGB, common anode

# controller index -> description; must match the order in the firmware's
# controller table (app/src/leds.c, devicetree nodelabels)
CONTROLLERS = [
    ("MAIN", "led_drv_main", "i2c1", "main board IS31FL3246 (IC2)"),
    ("RIGHT", "led_drv_right", "i2c2", "right half on J4 (main F.Cu side)"),
    ("LEFT", "led_drv_left", "i2c3", "left half on J5 (main B.Cu side)"),
]
BLADES = ["MAIN_RIGHT", "HALF_RIGHT", "MAIN_LEFT", "HALF_LEFT"]


def footprints(pcb_text):
    """Yield (ref, lib, x, y, rot, layer, {pinfunction: net}) per footprint."""
    for m in re.finditer(r'\n\t\(footprint "([^"]+)"', pcb_text):
        start = m.start() + 1
        depth, j = 0, start
        while True:
            c = pcb_text[j]
            if c == '"':
                j += 1
                while pcb_text[j] != '"':
                    j += 2 if pcb_text[j] == "\\" else 1
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        blk = pcb_text[start:j]
        at = re.search(r'\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)', blk)
        layer = re.search(r'\n\t\t\(layer "([^"]+)"\)', blk).group(1)
        ref = re.search(r'\(property "Reference" "([^"]+)"', blk).group(1)
        pads = {}
        for p in re.finditer(r'\(pad "(\d+)".*?\(net "([^"]*)"\).*?\(pinfunction "([^"]*)"\)',
                             blk, re.S):
            pads[p.group(3)] = p.group(2)
        yield (ref, m.group(1), float(at.group(1)), float(at.group(2)),
               float(at.group(3) or 0), layer, pads)


def edge_max_y(pcb_text):
    ys = []
    for m in re.finditer(r'\(gr_(?:line|arc|poly|rect)\s(.*?)\(layer "Edge\.Cuts"\)', pcb_text, re.S):
        ys += [float(v) for v in re.findall(r'\((?:start|end|mid|xy) [-\d.]+ ([-\d.]+)\)', m.group(1))]
    return max(ys)


def out_channel(net):
    m = re.search(r"OUT(\d+)_", net)
    if not m:
        raise ValueError(f"LED pad not on a driver output: {net}")
    return int(m.group(1)) - 1  # 0-based channel


def read_leds(pcb_path):
    text = pcb_path.read_text()
    leds = []
    for ref, lib, x, y, rot, layer, pads in footprints(text):
        if LED_LIB not in lib:
            continue
        ch = {}
        for func, net in pads.items():
            if func.startswith("K_R"):
                ch["r"] = out_channel(net)
            elif func.startswith("K_G"):
                ch["g"] = out_channel(net)
            elif func.startswith("K_B"):
                ch["b"] = out_channel(net)
        if set(ch) != {"r", "g", "b"}:
            raise ValueError(f"{pcb_path.name}:{ref} missing colour pads: {pads}")
        leds.append(dict(ref=ref, px=x, py=y, layer=layer, ch=ch))
    return text, leds


def build():
    global BASE_Y
    main_text, main_leds = read_leds(MAIN_PCB)
    _, half_leds = read_leds(HALF_PCB)
    BASE_Y = edge_max_y(main_text)
    t2 = BOARD_T / 2

    pixels = []
    # main board: in the X/Z plane, LEDs face +Y (F.Cu) or -Y (B.Cu)
    for l in main_leds:
        front = l["layer"] == "F.Cu"
        x = l["px"] - AXIS_X
        pixels.append(dict(
            board="MAIN", ctrl=0, ref=l["ref"], layer=l["layer"], ch=l["ch"],
            pos=(x, t2 if front else -t2, BASE_Y - l["py"]),
            normal=(0, 1 if front else -1, 0),
            blade=0 if x > 0 else 2,
        ))
    # half boards: in the Y/Z plane, LEDs face +X or -X
    for ctrl, sign, blade, board in ((1, +1, 1, "RIGHT"), (2, -1, 3, "LEFT")):
        for l in half_leds:
            fcu = l["layer"] == "F.Cu"
            nx = HALF_FCU_FACES[board] if fcu else -HALF_FCU_FACES[board]
            d = HALF_EDGE_OFFSET + (l["px"] - AXIS_X)
            pixels.append(dict(
                board=board, ctrl=ctrl, ref=l["ref"], layer=l["layer"], ch=l["ch"],
                pos=(nx * t2, sign * d, BASE_Y - l["py"]),
                normal=(nx, 0, 0),
                blade=blade,
            ))

    # tiers: cluster by height (LEDs within 3 mm share a tier), top = 0
    zs = sorted({round(p["pos"][2], 1) for p in pixels}, reverse=True)
    tiers = []
    for z in zs:
        if tiers and abs(tiers[-1][-1] - z) < 3.0:
            tiers[-1].append(z)
        else:
            tiers.append([z])
    zmin = min(p["pos"][2] for p in pixels)
    zmax = max(p["pos"][2] for p in pixels)
    for p in pixels:
        x, y, z = p["pos"]
        p["tier"] = next(i for i, t in enumerate(tiers) if any(abs(z - tz) < 3.0 for tz in t))
        bang = math.radians(p["blade"] * 90)
        vx = math.cos(bang) + p["normal"][0]
        vy = math.sin(bang) + p["normal"][1]
        p["azimuth"] = round(math.degrees(math.atan2(vy, vx))) % 360
        p["height"] = round(255 * (z - zmin) / (zmax - zmin))
        p["radius"] = math.hypot(x, y)
        p["name"] = f"{p['board']}_{p['ref']}"

    # order: top tier first, then counter-clockwise from +X (seen from above),
    # then outer before inner face of a quadrant
    pixels.sort(key=lambda p: (p["tier"], p["azimuth"],
                               (p["blade"] * 90 - (p["azimuth"] - 45)) % 360))
    for i, p in enumerate(pixels):
        p["index"] = i
    return pixels, len(tiers)


# --- writers ------------------------------------------------------------------

HDR = "/* AUTO-GENERATED by scripts/gen_led_geometry.py from the KiCad PCBs. DO NOT EDIT. */\n"


def write_json(pixels, ntiers, path):
    out = dict(
        generator="scripts/gen_led_geometry.py",
        units="mm",
        frame=dict(origin="tree axis at bottom edge of main board",
                   x="right, seen from main board front (F.Cu)",
                   y="out of main board front face",
                   z="up"),
        assumptions=dict(half_edge_offset_mm=HALF_EDGE_OFFSET,
                         half_fcu_faces={k: "+X" if v > 0 else "-X"
                                         for k, v in HALF_FCU_FACES.items()}),
        controllers=[dict(index=i, name=n, nodelabel=nl, bus=b, description=d)
                     for i, (n, nl, b, d) in enumerate(CONTROLLERS)],
        blades=[dict(index=i, name=n, azimuth_deg=i * 90) for i, n in enumerate(BLADES)],
        tiers=ntiers,
        leds=[dict(index=p["index"], name=p["name"], board=p["board"], ref=p["ref"],
                   pcb_layer=p["layer"], controller=p["ctrl"],
                   channel_r=p["ch"]["r"], channel_g=p["ch"]["g"], channel_b=p["ch"]["b"],
                   out_r=p["ch"]["r"] + 1, out_g=p["ch"]["g"] + 1, out_b=p["ch"]["b"] + 1,
                   x=round(p["pos"][0], 2), y=round(p["pos"][1], 2), z=round(p["pos"][2], 2),
                   normal=list(p["normal"]), azimuth_deg=p["azimuth"],
                   height_u8=p["height"], radius=round(p["radius"], 2),
                   tier=p["tier"], blade=p["blade"], blade_name=BLADES[p["blade"]])
              for p in pixels])
    path.write_text(json.dumps(out, indent=2) + "\n")


def write_csv(pixels, path):
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["index", "name", "controller", "OUT_R", "OUT_G", "OUT_B", "x_mm", "y_mm",
                    "z_mm", "nx", "ny", "nz", "azimuth_deg", "height_u8", "tier", "blade"])
        for p in pixels:
            w.writerow([p["index"], p["name"], CONTROLLERS[p["ctrl"]][0],
                        p["ch"]["r"] + 1, p["ch"]["g"] + 1, p["ch"]["b"] + 1,
                        *(round(v, 2) for v in p["pos"]), *p["normal"],
                        p["azimuth"], p["height"], p["tier"], BLADES[p["blade"]]])


def write_svg(pixels, path):
    W, H = 860, 440
    s = 3.2  # px per mm
    colors = ["#d33", "#3a3", "#36c", "#c80"]
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
         f'font-family="monospace" font-size="10">',
         '<rect width="100%" height="100%" fill="white"/>',
         '<text x="10" y="16" font-size="13">Oblique view (front-right, above), Z up</text>',
         '<text x="430" y="16" font-size="13">Top view (from +Z), Y up</text>']

    # oblique view: X right, Z up, Y drawn up-left; LED drawn 7 px off its face
    def obl(x, y, z):
        return 230 + (x - 0.6 * y) * s, 385 - (z + 0.35 * y) * s

    ax0, ay0 = obl(0, 0, 0)
    ax1, ay1 = obl(0, 0, 100)
    o.append(f'<line x1="{ax0:.0f}" y1="{ay0:.0f}" x2="{ax1:.0f}" y2="{ay1:.0f}" stroke="#bbb"/>')
    for i, (dx, dy) in enumerate([(1, 0), (0, 1), (-1, 0), (0, -1)]):
        bx, by = obl(dx * 40, dy * 40, 0)
        o.append(f'<line x1="{ax0:.0f}" y1="{ay0:.0f}" x2="{bx:.0f}" y2="{by:.0f}" '
                 f'stroke="{colors[i]}" stroke-width="2"/>')
    for p in pixels:
        x, y, z = p["pos"]
        cx, cy = obl(x + 2.2 * p["normal"][0], y + 2.2 * p["normal"][1], z)
        c = colors[p["blade"]]
        o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="7" fill="{c}" fill-opacity="0.25" stroke="{c}"/>')
        o.append(f'<text x="{cx:.1f}" y="{cy + 3:.1f}" text-anchor="middle">{p["index"]}</text>')
    # top view: x -> right, y -> up
    tx0, ty0, ts = 620, 225, 3.2
    for i, (dx, dy) in enumerate([(1, 0), (0, 1), (-1, 0), (0, -1)]):
        o.append(f'<line x1="{tx0}" y1="{ty0}" x2="{tx0 + dx * 45 * ts}" y2="{ty0 - dy * 45 * ts}" '
                 f'stroke="{colors[i]}" stroke-width="3"/>')
        o.append(f'<text x="{tx0 + dx * 52 * ts - 20}" y="{ty0 - dy * 52 * ts + 4}" fill="{colors[i]}">'
                 f'{BLADES[i]}</text>')
    seen = {}
    for p in pixels:
        x, y, _ = p["pos"]
        key = (round(x), round(y), p["normal"])
        k = seen.get(key, 0)
        seen[key] = k + 1
        cx = tx0 + x * ts + p["normal"][0] * (9 + 13 * k)
        cy = ty0 - y * ts - p["normal"][1] * (9 + 13 * k)
        o.append(f'<text x="{cx:.1f}" y="{cy + 3:.1f}" text-anchor="middle">{p["index"]}</text>')
    o.append(f'<text x="10" y="{H - 6}" fill="#666">indices = pixel index in rctree_led_map[] '
             f'(tier 0 = top). Colour = blade.</text>')
    o.append("</svg>")
    path.write_text("\n".join(o) + "\n")


def cq(v):
    return int(round(v * 10))


def write_c(pixels, ntiers, hdr_path, src_path):
    n = len(pixels)
    tier_first = [next(p["index"] for p in pixels if p["tier"] == t) for t in range(ntiers)] + [n]
    h = [HDR, "#ifndef RCTREE_LED_MAP_H_", "#define RCTREE_LED_MAP_H_", "",
         "#include <led_ctrl/led_ctrl.h>", "",
         f"#define RCTREE_LED_COUNT        {n}",
         f"#define RCTREE_LED_CTRL_COUNT   {len(CONTROLLERS)}",
         f"#define RCTREE_LED_TIER_COUNT   {ntiers}",
         f"#define RCTREE_LED_BLADE_COUNT  {len(BLADES)}", "",
         "/** Controller index used in led_pixel_info.ctrl */",
         "enum rctree_led_ctrl {"]
    for i, (name, nl, bus, desc) in enumerate(CONTROLLERS):
        h.append(f"\tRCTREE_CTRL_{name} = {i}, /* {desc}, {bus}, &{nl} */")
    h += ["};", "", "/** Blade index used in led_pixel_info.group (azimuth = index * 90 deg) */",
          "enum rctree_blade {"]
    for i, b in enumerate(BLADES):
        h.append(f"\tRCTREE_BLADE_{b} = {i},")
    h += ["};", "", "/** Pixel indices by board + KiCad reference (top tier first) */",
          "enum rctree_pixel {"]
    for p in pixels:
        h.append(f"\tRCTREE_PX_{p['name']} = {p['index']},")
    h += ["};", "",
          "/** First pixel index of each tier, plus RCTREE_LED_COUNT as end marker */",
          f"extern const uint8_t rctree_tier_first[RCTREE_LED_TIER_COUNT + 1];", "",
          "/** The LED map: hardware channels + geometry for every pixel */",
          "extern const struct led_pixel_info rctree_led_map[RCTREE_LED_COUNT];", "",
          "#endif /* RCTREE_LED_MAP_H_ */", ""]
    hdr_path.write_text("\n".join(h))

    c = [HDR, '#include "rctree_led_map.h"', "",
         "const uint8_t rctree_tier_first[RCTREE_LED_TIER_COUNT + 1] = {"
         + ", ".join(map(str, tier_first)) + "};", "",
         "/* positions in 0.1 mm, tree frame: X right, Y out of main front, Z up */",
         "const struct led_pixel_info rctree_led_map[RCTREE_LED_COUNT] = {"]
    for p in pixels:
        x, y, z = p["pos"]
        nx, ny, nz = (v * 127 for v in p["normal"])
        c.append(
            f"\t[RCTREE_PX_{p['name']}] = {{ .ctrl = RCTREE_CTRL_{p['board']}, "
            f".ch_r = {p['ch']['r']}, .ch_g = {p['ch']['g']}, .ch_b = {p['ch']['b']}, "
            f".x = {cq(x)}, .y = {cq(y)}, .z = {cq(z)}, "
            f".nx = {nx}, .ny = {ny}, .nz = {nz}, "
            f".azimuth = {p['azimuth']}, .height = {p['height']}, .tier = {p['tier']}, "
            f".group = RCTREE_BLADE_{BLADES[p['blade']]}, .name = \"{p['name']}\" }},")
    c += ["};", ""]
    src_path.write_text("\n".join(c))


def main():
    pixels, ntiers = build()
    geo = FW_DIR / "geometry"
    gen = FW_DIR / "app/src/generated"
    geo.mkdir(exist_ok=True)
    gen.mkdir(parents=True, exist_ok=True)
    write_json(pixels, ntiers, geo / "rctree_leds.json")
    write_csv(pixels, geo / "rctree_leds.csv")
    write_svg(pixels, geo / "rctree_leds.svg")
    write_c(pixels, ntiers, gen / "rctree_led_map.h", gen / "rctree_led_map.c")
    print(f"{len(pixels)} LEDs, {ntiers} tiers, base y = {BASE_Y}")
    for p in pixels:
        print(f"  {p['index']:2} {p['name']:12} ctrl={p['ctrl']} OUT{p['ch']['r'] + 1:>2}/"
              f"{p['ch']['g'] + 1:>2}/{p['ch']['b'] + 1:>2}  pos=({p['pos'][0]:6.1f},{p['pos'][1]:6.1f},"
              f"{p['pos'][2]:6.1f})  az={p['azimuth']:3}  tier={p['tier']}  h={p['height']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

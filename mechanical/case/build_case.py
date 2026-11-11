#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
3D-printable carrying case for the disassembled RCTree: the main board and
both halves lie flat in pockets made from the boards' own 3D models.

    pip install trimesh cascadio scipy scikit-image manifold3d lxml pillow
    python mechanical/case/build_case.py [--stl]

Needs KiCad's kicad-cli (STEP export of each board with its components).
Writes rctree_case_tray.3mf, rctree_case_lid.3mf and case_preview.png.

Design
  * Clamshell split at the boards' mid-plane. Each board sits in a **seat**:
    a pocket following the board outline, half the board thickness deep in
    the tray and in the lid, so the board edge is held between both halves.
  * Under and over the component areas there are **reliefs**: smooth pockets
    of one uniform depth per board side, deep enough for the tallest part.
  * Every pocket has a lead-in chamfer; the outer edges are chamfered.
  * Symmetric layout: the main board upright in the middle, a half on each
    side, tip down along the main board's slopes (the right one turned over,
    the case has reliefs on both sides). Finger scoops at the base of each board.
  * Four M3 x 16 screws with nuts close it: the heads sit in counterbores in
    the lid, the nuts in hex traps in the tray bottom (the depths are worked
    out so the nut is fully engaged and the tip stays inside the trap). The
    screws also align the lid. Positions are found automatically as mirror
    pairs with enough material around them.
  * Clean CAD geometry (manifold3d extrusions and booleans), prints without
    supports: the tray as is, the lid upside down (as exported).

All fits are the TOL_* values below (FDM, 0.4 mm nozzle). If boards are too
tight, raise TOL_BOARD_XY; if the nuts do not go in, raise TOL_NUT.
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BOARDS = {"main": ROOT / "electronics/RCTree/RCTree.kicad_pcb",
          "half": ROOT / "electronics/RCTree_Halves/RCTree_Halves.kicad_pcb"}

# ---- tolerances (mm) ---------------------------------------------------------------------
TOL_BOARD_XY = 0.45     # board outline to seat wall, per side
TOL_BOARD_Z = 0.10      # seat depth beyond half the board thickness, per half (0.2 play total)
TOL_RELIEF_XY = 1.00    # component area (courtyard / model) to relief wall: room for solder
TOL_RELIEF_Z = 0.80     # tallest component to relief floor / ceiling
TOL_SCREW = 0.20        # M3 shank to through hole, per side (3.4 mm hole)
TOL_HEAD = 0.30         # screw head to counterbore, per side
TOL_NUT = 0.15          # nut (across flats) to hex trap, per side (snug, no glue)
FIRST_LAYER = 0.30      # bed-side chamfer against elephant's foot

# ---- geometry (mm) -----------------------------------------------------------------------
PCB_T = 1.6
G = 0.2                 # analysis grid of the board models
GAP = 5.0               # minimum material between two pockets
WALL = 7.5              # outer wall: room for the snap rim/groove (and screw counterbores)
FLOOR = 2.0             # material under the deepest relief / above the tallest
CORNER_R = 6.0          # outer corner radius
EDGE_CHAMFER = 0.8      # outer edge chamfer (outside face) / 0.4 at the parting line
LEAD_IN = 0.4           # pocket lead-in chamfer
RELIEF_ROUND = 2.0      # rounding of the component relief outlines
MIN_SIDE_RELIEF = 3.0   # relief depth at least this on every board side (parts without 3D models)
THT_LEAD = 2.5          # through-hole leads + solder below the opposite board face
THT_PAD_MARGIN = 1.0    # relief radius around a through-hole pad beyond its copper
BOARD_CLEAR_MIN = 0.30  # collision test: board edge to seat wall at least this
PART_CLEAR_MIN = 0.50   # collision test: every component surface to the case at least this
MIN_WALL = 2.0          # thinnest wall / fin left anywhere (5 perimeters at 0.4 mm)
# snap fit: the tray's rim wraps the lid's stepped edge; four slotted tabs on
# the long sides carry a 45° bead that clicks into a groove around the lid
RIM_T, RIM_H = 2.0, 9.0           # rim wall thickness / height above the parting line
TOL_SNAP = 0.15                   # rim to lid step, per side
BEAD = 0.40                       # bead height (interference = BEAD - TOL_SNAP = 0.25 mm)
BEAD_FROM_TOP = 1.5               # bead centre below the rim top
TAB_W, SLOT_W = 16.0, 1.0         # snap tab width, slot either side of it
NOTCH_W = 22.0                    # finger notches in the rim on the short sides
# (strain at the tab root ~ 1.5 t d / L^2 = 1.5*2.0*0.25/7.5^2 = 1.3 %: fine for PLA/PETG)

SCREW_D, SCREW_L = 3.0, 16.0      # M3 x 16 (length under the head), --closure screws
HEAD_D, HEAD_H = 5.5, 3.0         # socket head cap (ISO 4762)
NUT_AF, NUT_H = 5.5, 2.4          # hex nut (ISO 4032)
THREAD_PAST_NUT = 1.0             # screw thread beyond the nut when closed
SCREW_WALL = 1.6                  # minimum material around head/nut pockets
SCOOP_R = 8.0
SCOOP_BELOW_BOARD = 3.5


def kicad_cli() -> str:
    for c in (shutil.which("kicad-cli"), "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"):
        if c and Path(c).exists():
            return c
    sys.exit("kicad-cli not found (install KiCad)")


def board_mesh(name: str, work: Path):
    import cascadio
    import trimesh
    step, glb = work / f"{name}.step", work / f"{name}.glb"
    if not step.exists():
        subprocess.run([kicad_cli(), "pcb", "export", "step", "--subst-models", "--force",
                        "-o", str(step), str(BOARDS[name])], check=True, capture_output=True)
    if not glb.exists():
        cascadio.step_to_glb(str(step), str(glb), 0.1, 0.5)
    sc = trimesh.load(glb)
    m = sc.to_geometry() if hasattr(sc, "to_geometry") else sc.dump(concatenate=True)
    m.apply_scale(1000.0)                                    # m -> mm; board 0 .. 1.6 in Z
    return m


def disk(r_mm: float):
    r = max(1, int(round(r_mm / G)))
    return np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) <= r


def footprints(pcb: Path) -> list:
    """Every footprint of a board, populated or not: side, courtyard hull and
    through-hole pads (board coordinates, mm, Y up like the STEP export)."""
    from scipy.spatial import ConvexHull
    text = pcb.read_text()
    out = []
    for block in text.split("\n\t(footprint ")[1:]:
        layer = re.search(r'\(layer "([FB])\.Cu"\)', block).group(1)
        at = re.search(r'\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)', block)
        X, Y, A = float(at.group(1)), float(at.group(2)), float(at.group(3) or 0)
        ca, sa = np.cos(np.radians(A)), np.sin(np.radians(A))

        def place(lx, ly):                                   # footprint-local -> board (Y up)
            x = X + lx * ca + ly * sa
            y = Y - lx * sa + ly * ca
            return (x, -y)

        crt, pads = [], []
        for item in block.split("\n\t\t(")[1:]:
            if "CrtYd" in item and item.startswith("fp_"):
                nums = re.findall(r'\((?:start|end|xy|center|mid) ([-\d.]+) ([-\d.]+)\)', item)
                pts = [(float(a), float(b)) for a, b in nums]
                if item.startswith("fp_circle") and len(pts) == 2:
                    (cx, cy), (ex, ey) = pts
                    r = np.hypot(ex - cx, ey - cy)
                    pts = [(cx + r * np.cos(t), cy + r * np.sin(t)) for t in np.linspace(0, 2 * np.pi, 16)]
                crt += [place(*q) for q in pts]
            elif item.startswith("pad ") and ("thru_hole" in item):
                pa = re.search(r'\(at ([-\d.]+) ([-\d.]+)', item)
                sz = re.search(r'\(size ([-\d.]+) ([-\d.]+)\)', item)
                if pa and sz:
                    pads.append((*place(float(pa.group(1)), float(pa.group(2))),
                                 max(float(sz.group(1)), float(sz.group(2))) / 2))
        hull = None
        if len(crt) >= 3:
            try:
                h = ConvexHull(np.array(crt))
                hull = np.array(crt)[h.vertices]
            except Exception:
                hull = None
        out.append({"side": layer, "hull": hull, "pads": pads})
    return out


def analyse(mesh, pcb: Path) -> dict:
    """Footprint, component areas and depths of one board (G grid). Component
    areas: the 3D models, plus every footprint's courtyard (populated or not,
    with or without a model), plus through-hole pads on the opposite side."""
    import trimesh
    from PIL import Image, ImageDraw
    v, _ = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, max_edge=G * 0.7,
                                            max_iter=30)
    # margin wider than the morphological radii below (dilation 1 mm + closing
    # 3 mm): erosion treats outside the array as empty and would otherwise trim
    # parts near the board's extreme edges out of the reliefs
    margin = 8.0
    lo = v[:, :2].min(axis=0) - margin
    ij = np.floor((v[:, :2] - lo) / G).astype(int)
    shape = tuple(ij.max(axis=0) + int(margin / G) + 1)
    top, bot = np.full(shape, -np.inf), np.full(shape, np.inf)
    np.maximum.at(top, (ij[:, 0], ij[:, 1]), v[:, 2])
    np.minimum.at(bot, (ij[:, 0], ij[:, 1]), v[:, 2])
    seen = np.isfinite(top)
    foot = ndimage.binary_fill_holes(ndimage.binary_closing(seen, disk(0.4)))

    def area(m):                                             # smooth uniform relief area
        m = ndimage.binary_dilation(m, disk(1.0))
        m = ndimage.binary_closing(m, disk(3.0))
        return ndimage.binary_fill_holes(m)

    below = seen & (bot < -0.15)
    above = seen & (top > PCB_T + 0.15)
    depth_below = float(-bot[below].min()) if below.any() else 0.0
    height_above = float(top[above].max() - PCB_T) if above.any() else 0.0

    def raster(polys, circles):
        img = Image.new("1", shape, 0)                      # (width=nx, height=ny)
        d = ImageDraw.Draw(img)
        for poly in polys:
            d.polygon([((x - lo[0]) / G, (y - lo[1]) / G) for x, y in poly], fill=1)
        for x, y, r in circles:
            cx, cy, rr = (x - lo[0]) / G, (y - lo[1]) / G, r / G
            d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=1)
        return np.asarray(img, bool).T                      # -> [i, j]

    fps = footprints(pcb)
    crt_top = raster([f["hull"] for f in fps if f["side"] == "F" and f["hull"] is not None], [])
    crt_bot = raster([f["hull"] for f in fps if f["side"] == "B" and f["hull"] is not None], [])
    # through-hole leads stick out on the side opposite their part
    tht_bot = raster([], [(x, y, r + THT_PAD_MARGIN) for f in fps if f["side"] == "F"
                          for x, y, r in f["pads"]])
    tht_top = raster([], [(x, y, r + THT_PAD_MARGIN) for f in fps if f["side"] == "B"
                          for x, y, r in f["pads"]])
    below = below | crt_bot | tht_bot
    above = above | crt_top | tht_top
    if below.any():
        depth_below = max(depth_below, MIN_SIDE_RELIEF, THT_LEAD if tht_bot.any() else 0.0)
    if above.any():
        height_above = max(height_above, MIN_SIDE_RELIEF, THT_LEAD if tht_top.any() else 0.0)
    n_parts = sum(1 for f in fps if f["hull"] is not None)
    ys = np.where(foot.any(axis=0))[0]
    xs = np.where(foot[:, ys[0] + int(3 / G)])[0]
    return {"foot": foot, "below": area(below), "above": area(above),
            "depth_below": depth_below, "height_above": height_above,
            "scoop": ((xs.min() + xs.max()) / 2, float(ys[0])),
            # for the collision test: the model surface points, in this grid's frame
            "points": v, "lo": lo, "shape": shape, "k": 0, "flipped": False,
            "n_courtyards": n_parts}


def rot(a: dict, k: int) -> dict:
    out = dict(a, k=(a.get("k", 0) + k) % 4)
    for key in ("foot", "below", "above"):
        out[key] = np.rot90(a[key], k)
    x, y = a["scoop"]
    nx, ny = a["foot"].shape
    for _ in range(k % 4):                                  # rot90: (x, y) -> (ny-1-y, x)
        x, y = ny - 1 - y, x
        nx, ny = ny, nx
    out["scoop"] = (x, y)
    return out


def flip(a: dict) -> dict:
    """The board turned over (mirrored in X, top and bottom swapped)."""
    assert a.get("k", 0) == 0, "flip before rotating"
    out = dict(a, foot=a["foot"][::-1], below=a["above"][::-1], above=a["below"][::-1],
               depth_below=a["height_above"], height_above=a["depth_below"], flipped=True)
    out["scoop"] = (a["foot"].shape[0] - 1 - a["scoop"][0], a["scoop"][1])
    return out


def tip_up(a: dict) -> dict:
    """Rotate so the tree's tip points +Y (the narrow end of the footprint)."""
    widths = a["foot"].sum(axis=0)
    ys = np.where(widths > 0)[0]
    lower, upper = widths[ys[: len(ys) // 4]].mean(), widths[ys[-len(ys) // 4:]].mean()
    return a if upper < lower else rot(a, 2)


def layout(main: dict, half: dict) -> list:
    """Main board upright in the middle, one half on each side, all three
    component side up (as they are mounted). Each half takes the rotation
    that packs closest to its side of the main board; both sit at the same
    gap and are centred on the main board vertically.
    Returns (part, offset in G cells)."""
    main = tip_up(main)
    gap = int(round((GAP + 2 * TOL_RELIEF_XY) / G))

    def solid(a):
        return a["foot"] | a["below"] | a["above"]

    m = solid(main)
    my = np.where(m.any(axis=0))[0]
    m_cy = (my[0] + my[-1]) / 2
    placed = [(main, np.array([0, 0]))]
    for side in (-1, 1):
        best = None
        for k in range(4):
            cand = rot(half, k)
            h = solid(cand)
            hy = np.where(h.any(axis=0))[0]
            dy = int(round(m_cy - (hy[0] + hy[-1]) / 2))
            grown = ndimage.binary_dilation(h, disk(gap * G))
            pad = h.shape[0] + 5
            W = m.shape[0] + 2 * pad
            canvas = np.zeros((W, m.shape[1] + 2 * h.shape[1]), bool)
            oy = h.shape[1] // 2
            canvas[pad:pad + m.shape[0], oy:oy + m.shape[1]] = m
            xs = range(0, pad + m.shape[0]) if side < 0 else range(W - h.shape[0], pad - 1, -1)
            last = None
            for x in xs:
                sl = canvas[x:x + h.shape[0], oy + dy:oy + dy + h.shape[1]]
                if sl.shape != h.shape or (sl & grown).any():
                    break
                last = x
            if last is None:
                continue
            extent = (pad + m.shape[0] - last) if side < 0 else (last + h.shape[0] - pad)
            if best is None or extent < best[0]:
                best = (extent, cand, last - pad, dy)
        _, cand, dx, dy = best
        placed.append((cand, np.array([dx, dy])))
    return placed


# ---- 2D / 3D helpers (manifold3d) -------------------------------------------------------------

def section(mask, offset_cells):
    """CrossSection (mm) of a boolean mask on the G grid, placed at offset_cells."""
    import manifold3d as mf
    from skimage import measure
    padded = np.pad(mask.astype(float), 1)
    loops = []
    for c in measure.find_contours(padded, 0.5):
        c = measure.approximate_polygon(c, tolerance=0.3)
        if len(c) < 4:
            continue
        pts = (c[:-1] - 1 + 0.5 + np.asarray(offset_cells)) * G
        loops.append(pts)
    return mf.CrossSection(loops, mf.FillRule.EvenOdd)


def offset(cs, d: float):
    import manifold3d as mf
    return cs.offset(d, mf.JoinType.Round, 2.0, 48) if d else cs


def relief(cs):
    """Uniform, smooth relief outline: clearance, then round off notches and corners."""
    # grow, then shrink: rounds the outline and fills gaps narrower than MIN_WALL
    # (they would leave fins too thin to print)
    r = max(RELIEF_ROUND, MIN_WALL / 2)
    cs = offset(cs, TOL_RELIEF_XY + r).offset(-r, __import__(
        "manifold3d").JoinType.Round, 2.0, 48)
    return cs.simplify(0.15)


def prism(cs, z0: float, z1: float):
    return cs.extrude(z1 - z0).translate((0, 0, z0))


def pocket(cs, z_open: float, depth: float, lead_in: float = LEAD_IN, steps: int = 3):
    """Pocket opening at z_open going down `depth`, with a stepped 45° lead-in."""
    p = prism(cs, z_open - depth, z_open + 1.0)
    for i in range(steps):
        h = lead_in * (i + 1) / steps
        p = p + prism(offset(cs, lead_in - h + lead_in / steps), z_open - h, z_open + 1.0)
    return p


def rounded_rect(w: float, h: float, r: float):
    import manifold3d as mf
    return offset(mf.CrossSection.square((w - 2 * r, h - 2 * r)).translate((r, r)), r)


def block(w: float, h: float, height: float, c_bottom: float, c_top: float):
    """Rounded box with chamfered bottom and top edges."""
    import manifold3d as mf
    slabs = []
    for z, inset in ((0.0, c_bottom), (c_bottom, 0.0), (height - c_top, 0.0), (height, c_top)):
        slabs.append(rounded_rect(w, h, CORNER_R).offset(-inset, mf.JoinType.Round, 2.0, 48)
                     .extrude(1e-3).translate((0, 0, min(z, height - 1e-3))))
    return mf.Manifold.batch_hull(slabs)


def cylinder(x, y, z0, h, d, chamfer_top=0.0):
    import manifold3d as mf
    c = mf.Manifold.cylinder(h - chamfer_top, d / 2, d / 2, 64).translate((x, y, z0))
    if chamfer_top:
        c = c + mf.Manifold.cylinder(chamfer_top, d / 2, d / 2 - chamfer_top, 64).translate(
            (x, y, z0 + h - chamfer_top))
    return c


def to_trimesh(m):
    import trimesh
    mesh = m.to_mesh()
    return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts),
                           process=False)          # already manifold; merging would break it


# ---- the case ----------------------------------------------------------------------------------

def build(closure: str = "snap"):
    import manifold3d as mf
    work = HERE / "build"
    work.mkdir(exist_ok=True)
    data = {n: analyse(board_mesh(n, work), BOARDS[n]) for n in ("main", "half")}
    for n, a in data.items():
        print(f"{n}: {a['foot'].shape[0] * G:.0f} x {a['foot'].shape[1] * G:.0f} mm, "
              f"{a['n_courtyards']} footprints, reliefs {a['depth_below']:.1f} mm below / "
              f"{a['height_above']:.1f} mm above the board")
    placed = layout(data["main"], data["half"])

    # 2D shapes per board (mm), then shift so the case starts at (0, 0)
    boards = []
    for a, o in placed:
        boards.append({
            "seat": offset(section(a["foot"], o), TOL_BOARD_XY),
            "below": relief(section(a["below"], o)) if a["below"].any() else None,
            "above": relief(section(a["above"], o)) if a["above"].any() else None,
            "depth_below": a["depth_below"], "height_above": a["height_above"],
            "scoop": ((a["scoop"][0] + o[0]) * G, (a["scoop"][1] + o[1]) * G)})
    allc = mf.CrossSection.batch_boolean(
        [b[k] for b in boards for k in ("seat", "below", "above") if b[k] is not None],
        mf.OpType.Add)
    (x0, y0), (x1, y1) = np.array(allc.bounds()[:2]), np.array(allc.bounds()[2:])
    shift = (WALL - x0, WALL - y0)
    W, H = x1 - x0 + 2 * WALL, y1 - y0 + 2 * WALL
    for b in boards:
        for k in ("seat", "below", "above"):
            if b[k] is not None:
                b[k] = b[k].translate(shift)
        b["scoop"] = (b["scoop"][0] + shift[0], b["scoop"][1] + shift[1])

    half_t = PCB_T / 2
    deep = max(b["depth_below"] for b in boards) + TOL_RELIEF_Z
    tall = max(b["height_above"] for b in boards) + TOL_RELIEF_Z
    tray_h = half_t + deep + FLOOR
    lid_h = half_t + tall + FLOOR

    total = tray_h + lid_h
    global SCOOP_CLIP
    SCOOP_CLIP = rounded_rect(W, H, CORNER_R).offset(-(RIM_T + TOL_SNAP + BEAD + MIN_WALL),
                                                    mf.JoinType.Round)
    ctx = {"placed": placed, "shift": shift, "tray_h": tray_h, "W": W, "H": H}
    if closure == "snap":
        tray, lid, assembled = closed_by_snap(boards, W, H, tray_h, lid_h)
        ctx["lid_assembled"] = assembled
        return tray, lid, (W, H, tray_h, lid_h), ctx

    # screws: head counterbore in the lid, nut trap in the tray bottom; the clamped
    # length leaves the nut fully engaged and the tip inside the trap
    clamp = SCREW_L - NUT_H - THREAD_PAST_NUT
    nut_depth = (SCREW_L - clamp) + 0.3                     # tip stays 0.3 mm inside
    head_depth = total - clamp - nut_depth
    if head_depth < HEAD_H:
        sys.exit(f"case {total:.1f} mm too thin for M3x{SCREW_L:.0f} (head would stick out)")
    if nut_depth > tray_h - 1.0:
        sys.exit("tray too thin for the nut trap")
    pockets = mf.CrossSection.batch_boolean(
        [b[k] for b in boards for k in ("seat", "below", "above") if b[k] is not None]
        + [mf.CrossSection.circle(SCOOP_R, 48).translate(b["scoop"]) for b in boards],
        mf.OpType.Add)
    screws = screw_positions(W, H, pockets)
    print("screws at", [(round(x, 1), round(y, 1)) for x, y in screws],
          f"(head recessed {head_depth - HEAD_H:.1f} mm, nut trap {nut_depth:.1f} mm deep)")

    # ---- tray: mating face at z = tray_h (board mid-plane), printed as is
    tray = block(W, H, tray_h, FIRST_LAYER + 0.3, 0.4)
    cuts = []
    for b in boards:
        cuts.append(pocket(b["seat"], tray_h, half_t + TOL_BOARD_Z))
        if b["below"] is not None:
            cuts.append(pocket(b["below"], tray_h, half_t + b["depth_below"] + TOL_RELIEF_Z))
        sx, sy = b["scoop"]
        scoop_depth = min(tray_h - FLOOR + 0.5, half_t + SCOOP_BELOW_BOARD)
        cuts.append(cylinder(sx, sy, tray_h - scoop_depth, scoop_depth + 1, 2 * SCOOP_R))
    nut_r = (NUT_AF / 2 + TOL_NUT) / np.cos(np.pi / 6)      # hex circumradius
    for x, y in screws:
        cuts.append(cylinder(x, y, -1, tray_h + 2, SCREW_D + 2 * TOL_SCREW))
        cuts.append(mf.CrossSection.circle(nut_r, 6).translate((x, y)).extrude(nut_depth + 1)
                    .translate((0, 0, -1)))
    tray = tray - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)

    # ---- lid: modelled closed on top of the tray, then flipped for printing
    lid = block(W, H, lid_h, 0.4, EDGE_CHAMFER).translate((0, 0, tray_h))
    cuts = []
    flip = lambda cs: cs                                     # noqa: E731 (same XY, mirrored later)
    for b in boards:
        cuts.append(pocket_up(flip(b["seat"]), tray_h, half_t + TOL_BOARD_Z))
        if b["above"] is not None:
            cuts.append(pocket_up(flip(b["above"]), tray_h, half_t + b["height_above"] + TOL_RELIEF_Z))
    for x, y in screws:
        cuts.append(cylinder(x, y, tray_h - 1, lid_h + 2, SCREW_D + 2 * TOL_SCREW))
        cuts.append(cylinder(x, y, total - head_depth, head_depth + 1, HEAD_D + 2 * TOL_HEAD))
    lid = lid - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    # print orientation: outer face on the bed
    ctx["lid_assembled"] = lid
    lid = lid.rotate((0, 180, 0)).translate((W, 0, tray_h + lid_h))   # turned over, not mirrored

    # bed-side chamfer of the tray is the elephant's-foot allowance; the lid's
    # outer (bed) edge gets EDGE_CHAMFER from the block above
    return tray, lid, (W, H, tray_h, lid_h), ctx


SCOOP_CLIP = None       # set by build(): area the finger scoops may use


def board_cuts(boards, tray_h):
    """Seats, reliefs and finger scoops: (tray cuts, lid cuts), lid modelled above the tray."""
    half_t = PCB_T / 2
    tc, lc = [], []
    for b in boards:
        tc.append(pocket(b["seat"], tray_h, half_t + TOL_BOARD_Z))
        if b["below"] is not None:
            tc.append(pocket(b["below"], tray_h, half_t + b["depth_below"] + TOL_RELIEF_Z))
        sx, sy = b["scoop"]
        scoop_depth = min(tray_h - FLOOR + 0.5, half_t + SCOOP_BELOW_BOARD)
        scoop = __import__("manifold3d").CrossSection.circle(SCOOP_R, 64).translate((sx, sy))
        if SCOOP_CLIP is not None:                          # keep the outer wall/rim intact
            scoop = scoop ^ SCOOP_CLIP
        tc.append(prism(scoop, tray_h - scoop_depth, tray_h + 0.5))
        lc.append(pocket_up(b["seat"], tray_h, half_t + TOL_BOARD_Z))
        if b["above"] is not None:
            lc.append(pocket_up(b["above"], tray_h, half_t + b["height_above"] + TOL_RELIEF_Z))
    return tc, lc


def remove_fins(m, z0: float, z1: float, region):
    """Cut away material thinner than MIN_WALL inside `region` between z0 and z1
    (fins left between two nearly touching cavities print badly)."""
    import manifold3d as mf
    cuts = []
    jt = mf.JoinType.Round
    for z in np.arange(z0 + 0.1, z1, 0.2):
        cs = m.slice(z) ^ region
        thin = cs - cs.offset(-MIN_WALL / 2, jt).offset(MIN_WALL / 2, jt)
        pieces = [p for p in thin.decompose() if p.area() > 0.2]
        if pieces:
            cs_thin = mf.CrossSection.batch_boolean(pieces, mf.OpType.Add).offset(0.05, jt)
            cuts.append(prism(cs_thin, z - 0.11, z + 0.11))
    return m - mf.Manifold.batch_boolean(cuts, mf.OpType.Add) if cuts else m


def ring(outer, width: float):
    """Band of `width` just inside the outline `outer`."""
    import manifold3d as mf
    return outer - outer.offset(-width, mf.JoinType.Round, 2.0, 48)


def closed_by_snap(boards, W, H, tray_h, lid_h):
    import manifold3d as mf
    O = rounded_rect(W, H, CORNER_R)
    top = tray_h + RIM_H
    bead_z = top - BEAD_FROM_TOP
    tc, lc = board_cuts(boards, tray_h)

    # ---- tray: body + rim, printed as is
    tray = block(W, H, top, FIRST_LAYER + 0.3, 0.6)
    inner = O.offset(-RIM_T, mf.JoinType.Round, 2.0, 48)
    tc.append(prism(inner, tray_h, top + 1))
    for i in range(3):                                      # lead-in chamfer on the rim top
        c = 0.6 * (3 - i) / 3
        tc.append(prism(O.offset(-(RIM_T - c), mf.JoinType.Round, 2.0, 48), top - c, top + 1))
    tabs = [(side, y) for side in (0, 1) for y in (H * 0.3, H * 0.7)]
    for side, y in tabs:                                    # slots free each tab
        x0 = -1 if side == 0 else W - RIM_T - 1
        for ys in (y - TAB_W / 2 - SLOT_W, y + TAB_W / 2):
            tc.append(mf.Manifold.cube((RIM_T + 2, SLOT_W, RIM_H + 1)).translate((x0, ys, tray_h)))
    for yn in (0, H):                                       # finger notches, short sides
        tc.append(mf.Manifold.cube((NOTCH_W, RIM_T + 2, RIM_H + 1))
                  .translate((W / 2 - NOTCH_W / 2, yn - 1 if yn == 0 else yn - RIM_T - 1,
                              tray_h + 1.0)))
    tray = tray - mf.Manifold.batch_boolean(tc, mf.OpType.Add)
    beads = []
    tri = mf.CrossSection([[(0.0, -BEAD), (BEAD, 0.0), (0.0, BEAD)]])   # 45° flanks
    for side, y in tabs:
        b = tri.extrude(TAB_W - 1.0).rotate((90, 0, 0))        # profile in XZ, length along -Y
        b = b.translate((0, y + (TAB_W - 1.0) / 2, bead_z))
        if side == 0:
            b = b.translate((RIM_T - 0.01, 0, 0))
        else:
            b = b.mirror((1, 0, 0)).translate((W - RIM_T + 0.01, 0, 0))
        beads.append(b)
    tray = tray + mf.Manifold.batch_boolean(beads, mf.OpType.Add)
    interior = O.offset(-(RIM_T + TOL_SNAP + BEAD + 0.1 + MIN_WALL), mf.JoinType.Round)
    tray = remove_fins(tray, FIRST_LAYER + 0.3, tray_h, interior)

    # ---- lid: stepped edge for the rim + snap groove, modelled above the tray
    lid = block(W, H, lid_h, 0.4, EDGE_CHAMFER).translate((0, 0, tray_h))
    step = RIM_T + TOL_SNAP
    lc.append(prism(ring(O, step), tray_h - 1, top + 0.2))
    S = O.offset(-step, mf.JoinType.Round, 2.0, 48)
    for i in range(4):                                      # V groove (45°), a bit deeper than the bead
        d = (BEAD + 0.1) * (4 - i) / 4
        lc.append(prism(ring(S, d), bead_z - d, bead_z + d))
    for i in range(3):                                      # lead-in on the step's lower edge
        c = 0.5 * (3 - i) / 3
        lc.append(prism(ring(S, c), tray_h - 1, tray_h + c))
    lid = lid - mf.Manifold.batch_boolean(lc, mf.OpType.Add)
    lid = remove_fins(lid, tray_h, tray_h + lid_h - EDGE_CHAMFER,
                      O.offset(-(step + BEAD + 0.1 + MIN_WALL), mf.JoinType.Round))
    assembled = lid
    # print orientation: turned over (rotation about Y), outer face on the bed.
    # A mirror here would make a mirror-image lid that does not fit the boards.
    lid = lid.rotate((0, 180, 0)).translate((W, 0, tray_h + lid_h))
    print(f"snap fit: rim {RIM_T} x {RIM_H} mm, 4 tabs, interference {BEAD - TOL_SNAP:.2f} mm")
    return tray, lid, assembled


def screw_positions(W: float, H: float, pockets) -> list:
    """Four screws on a centred rectangle near the corners, each with SCREW_WALL
    of material to the outer edge and to every pocket."""
    from PIL import Image, ImageDraw
    r = (max(HEAD_D + 2 * TOL_HEAD, (NUT_AF / 2 + TOL_NUT) * 2 / np.cos(np.pi / 6))) / 2
    allowed = (rounded_rect(W, H, CORNER_R).offset(-(r + SCREW_WALL + 0.4),
                                                   __import__("manifold3d").JoinType.Round)
               - offset(pockets, r + SCREW_WALL))
    px = 4.0                                                # raster, px per mm
    w, h = int(W * px) + 1, int(H * px) + 1
    img = np.zeros((h, w), bool)
    for loop in allowed.to_polygons():
        tmp = Image.new("1", (w, h), 0)
        ImageDraw.Draw(tmp).polygon([(x * px, y * px) for x, y in loop], fill=1)
        img ^= np.asarray(tmp, bool)
    # a centred rectangle of four screws: the same inset from the side edges
    # and the same inset from the top and bottom edges, as small as fits
    ok = img & img[:, ::-1] & img[::-1, :] & img[::-1, ::-1]
    best = None
    for y in range(h // 2):
        xs = np.where(ok[y, : w // 2])[0]
        if len(xs):
            x = xs[0]
            score = x + y
            if best is None or score < best[0]:
                best = (score, x, y)
    if best is None:
        sys.exit("no room for the screws: increase WALL")
    _, x, y = best
    dx, dy = x / px, y / px
    return [(dx, dy), (W - dx, dy), (dx, H - dy), (W - dx, H - dy)]


def pocket_up(cs, z_open: float, depth: float, lead_in: float = LEAD_IN, steps: int = 3):
    """Pocket opening at z_open going up `depth` (lid modelled above the tray)."""
    p = prism(cs, z_open - 1.0, z_open + depth)
    for i in range(steps):
        h = lead_in * (i + 1) / steps
        p = p + prism(offset(cs, lead_in - h + lead_in / steps), z_open - 1.0, z_open + h)
    return p


def preview(parts, path: Path) -> None:
    """Shaded top views from 0.15 mm slices (no OpenGL needed)."""
    from PIL import Image, ImageDraw
    px = 4.0                                                # pixels per mm
    imgs = []
    for m in parts:
        (x0, y0, z0), (x1, y1, z1) = np.array(m.bounding_box()[:3]), np.array(m.bounding_box()[3:])
        w, h = int((x1 - x0) * px) + 2, int((y1 - y0) * px) + 2
        hmap = np.zeros((h, w))
        for z in np.arange(z0 + 0.075, z1, 0.15):
            im = Image.new("L", (w, h), 0)
            d = ImageDraw.Draw(im)
            polys = m.slice(z).to_polygons()
            # even-odd fill of all loops
            for loop in polys:
                pts = [((x - x0) * px, (y1 - y) * px) for x, y in loop]
                if len(pts) > 2:
                    tmp = Image.new("L", (w, h), 0)
                    ImageDraw.Draw(tmp).polygon(pts, fill=1)
                    im = Image.fromarray(np.asarray(im) ^ np.asarray(tmp))
            hmap = np.where(np.asarray(im) > 0, z - z0, hmap)
        gy, gx = np.gradient(hmap)
        light = np.clip(0.75 + 1.2 * (gx - gy) / (1 + np.hypot(gx, gy)), 0.2, 1.15)
        base = 0.45 + 0.55 * hmap / (hmap.max() + 1e-9)
        rgb = np.stack([base * light * c for c in (0.36, 0.62, 0.45)], -1)
        rgb = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
        rgb[hmap <= 0] = 255
        imgs.append(rgb)
    hh = max(i.shape[0] for i in imgs)
    row = [np.pad(i, ((0, hh - i.shape[0]), (0, 40), (0, 0)), constant_values=255) for i in imgs]
    Image.fromarray(np.hstack(row)).save(path)


def board_points(ctx) -> np.ndarray:
    """Surface points of the real 3D boards (all models), placed in the closed case."""
    out = []
    for a, o in ctx["placed"]:
        v = a["points"]
        u = (v[:, 0] - a["lo"][0]) / G
        w = (v[:, 1] - a["lo"][1]) / G
        z = v[:, 2].copy()
        nx, ny = a["shape"]
        if a["flipped"]:
            u, z = nx - u, PCB_T - z
        for _ in range(a["k"]):                              # same mapping as np.rot90
            u, w = ny - w, u
            nx, ny = ny, nx
        X = (u + o[0]) * G + ctx["shift"][0]
        Y = (w + o[1]) * G + ctx["shift"][1]
        Z = ctx["tray_h"] + (z - PCB_T / 2)
        out.append(np.stack([X, Y, Z], 1))
    pts = np.concatenate(out)
    return np.unique(np.round(pts / 0.05) * 0.05, axis=0)    # thin out to a 0.05 mm grid


def collision_test(tray, lid, ctx, pts=None, tray_tight_ok=False) -> bool:
    """Real 3D boards (every model) in the closed case: any point inside the
    case material is a collision; closer than COLLISION_CLEAR is reported too.
    Also checks that the printed lid, turned back over, is the modelled lid."""
    import manifold3d as mf
    from PIL import Image, ImageDraw
    W, H, th = ctx["W"], ctx["H"], ctx["tray_h"]
    pts = board_points(ctx) if pts is None else pts
    px = 10.0                                                # raster: 0.1 mm
    w, h = int(W * px) + 2, int(H * px) + 2

    def raster(cs):
        img = np.zeros((h, w), bool)
        for loop in cs.to_polygons():
            tmp = Image.new("1", (w, h), 0)
            ImageDraw.Draw(tmp).polygon([(x * px, y * px) for x, y in loop], fill=1)
            img ^= np.asarray(tmp, bool)
        return img

    ok = True
    for name, part in (("tray", tray), ("lid", ctx["lid_assembled"])):
        hits, near_board, near_part, where = 0, 0, 0, []
        for z in np.arange(pts[:, 2].min(), pts[:, 2].max() + 0.05, 0.1):
            sel = pts[np.abs(pts[:, 2] - z) <= 0.05]
            if not len(sel):
                continue
            cs = part.slice(z)
            if cs.is_empty():
                continue
            ix = np.clip((sel[:, 0] * px).astype(int), 0, w - 1)
            iy = np.clip((sel[:, 1] * px).astype(int), 0, h - 1)
            inside = raster(cs)[iy, ix]
            body = abs(z - th) <= PCB_T / 2 + 0.05               # the PCB itself vs its seat
            clear = BOARD_CLEAR_MIN if body else PART_CLEAR_MIN
            close = raster(cs.offset(clear, mf.JoinType.Round))[iy, ix] & ~inside
            hits += int(inside.sum())
            if body:
                near_board += int(close.sum())
            else:
                near_part += int(close.sum())
            if inside.any():
                where.append((round(float(z - th), 1), [round(float(c), 1) for c in sel[inside][0][:2]]))
        bad = hits or near_board or near_part
        status = "COLLISION" if hits else "TOO TIGHT" if bad else "OK"
        print(f"  {name}: {len(pts)} board points: {hits} inside material, {near_board} board-edge "
              f"points < {BOARD_CLEAR_MIN} mm, {near_part} component points < {PART_CLEAR_MIN} mm "
              f"-> {status}" + (f"  first at z{where[0][0]:+} mm, xy {where[0][1]}" if where else ""))
        if name == "tray" and tray_tight_ok and not hits:
            print("    (tray already printed: only collisions count, its tighter clearances are accepted)")
            continue
        ok &= not bad
    # the printed lid turned back over must be exactly the modelled lid
    if lid is None:
        return ok and (tray ^ ctx["lid_assembled"]).volume() < 1e-3
    lid_h = lid.bounding_box()[5] - lid.bounding_box()[2]
    back = lid.translate((-W, 0, -(th + lid_h))).rotate((0, 180, 0))
    same = (back - ctx["lid_assembled"]).volume() < 1e-3 * ctx["lid_assembled"].volume()
    print(f"  printed lid turned back over == modelled lid: {same}")
    gap = (tray ^ ctx["lid_assembled"]).volume()
    print(f"  tray/lid overlap when closed: {gap:.3f} mm3")
    return ok and same and gap < 1e-3


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stl", action="store_true", help="also write STL files")
    ap.add_argument("--closure", choices=("snap", "screws"), default="snap",
                    help="snap fit (default) or M3 x 16 screws with nuts")
    args = ap.parse_args()
    global WALL
    if args.closure == "screws":
        WALL = 7.0
    tray, lid, (W, H, tray_h, lid_h), ctx = build(args.closure)
    print("collision test (real 3D boards, every component, in the closed case):")
    if not collision_test(tray, lid, ctx):
        sys.exit("collision test failed: nothing written")
    for name, m in (("tray", tray), ("lid", lid)):
        mesh = to_trimesh(m)
        mesh.export(HERE / f"rctree_case_{name}.3mf")
        if args.stl:
            mesh.export(HERE / f"rctree_case_{name}.stl")
        print(f"{name}: {len(mesh.faces)} triangles, watertight={mesh.is_watertight}, "
              f"height {m.bounding_box()[5] - m.bounding_box()[2]:.1f} mm")
    print(f"closed case: {W:.1f} x {H:.1f} x {tray_h + lid_h:.1f} mm")
    preview([tray, lid], HERE / "case_preview.png")


if __name__ == "__main__":
    main()

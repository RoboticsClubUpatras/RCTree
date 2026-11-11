#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
A new lid for the tray printed from the a626a88 version of the case
(rctree_case_tray_v1.3mf, 116.5 x 122.9 mm, snap rim).

    python mechanical/case/printed_v1/lid_for_printed_tray.py

* The tray and its board layout are rebuilt with the generator of that
  version (build_case_v1.py; checked to be identical to the printed file).
  In it the left half lies turned over (component side down), the main board
  and the right half component side up.
* The lid is made with the current generator's rules: pockets cover every
  footprint (fitted or not, courtyard + 3D model), 1 mm room for solder,
  through-hole leads, and it is turned over for printing (rotated, not
  mirrored: the mirrored lid of that version did not fit).
* Snap groove, step and outline match the printed tray exactly.
* Collision test with the real 3D boards in printed tray + new lid before
  anything is written.

Writes rctree_case_lid_for_v1_tray.3mf next to this script.
"""

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import build_case as cur        # noqa: E402  current rules
import build_case_v1 as v1      # noqa: E402  the printed version


def placement(a_v1, o, shift):
    """Board coordinates (STEP, mm) -> case coordinates for one part of the
    printed layout: returns (affine 2x3 for XY, flipped)."""
    def apply(x, y, z):
        u = (x - a_v1["lo"][0]) / v1.G
        w = (y - a_v1["lo"][1]) / v1.G
        for op, k, (nx, ny) in a_v1["ops"]:
            if op == "rot":
                for _ in range(k):
                    u, w = ny - w, u
                    nx, ny = ny, nx
            else:                                           # flip
                u, z = nx - u, v1.PCB_T - z
        return (u + o[0]) * v1.G + shift[0], (w + o[1]) * v1.G + shift[1], z

    p0, px, py = apply(0, 0, 0), apply(1, 0, 0), apply(0, 1, 0)
    m = np.array([[px[0] - p0[0], py[0] - p0[0], p0[0]],
                  [px[1] - p0[1], py[1] - p0[1], p0[1]]])
    flipped = sum(1 for op, _, _ in a_v1["ops"] if op == "flip") % 2 == 1
    return m, flipped, apply


def to_case(cs_board, m):
    import manifold3d as mf
    loops = []
    for loop in cs_board.to_polygons():
        pts = np.asarray(loop)
        loops.append(pts @ m[:, :2].T + m[:, 2])
    return mf.CrossSection(loops, mf.FillRule.EvenOdd)


def board_cs(mask, lo):
    """CrossSection of an analysis mask in board coordinates (mm)."""
    return cur.section(mask, (0, 0)).translate((float(lo[0]), float(lo[1])))


def main() -> None:
    import manifold3d as mf
    # ---- the printed tray and its layout
    tray, _, (W, H, tray_h, _) = v1.build("snap")
    ctx_v1 = v1.LAST_CTX
    printed = __import__("trimesh").load(HERE / "rctree_case_tray_v1.3mf", force="mesh")
    rebuilt = cur.to_trimesh(tray)
    if abs(printed.volume - rebuilt.volume) > 0.5:
        sys.exit("rebuilt tray differs from the printed one")
    print(f"printed tray rebuilt: {W:.1f} x {H:.1f} mm, tray_h {tray_h:.2f} mm (identical)")

    # ---- current analysis (every footprint), placed like the printed layout
    work = cur.HERE / "build"
    data = {n: cur.analyse(cur.board_mesh(n, work), cur.BOARDS[n]) for n in ("main", "half")}
    names = ["main", "half", "half"]
    parts, pts_all = [], []
    for name, (a_v1, o) in zip(names, ctx_v1["placed"]):
        a = data[name]
        m, flipped, apply = placement(a_v1, o, ctx_v1["shift"])
        up_mask, up_h = (a["below"], a["depth_below"]) if flipped else (a["above"], a["height_above"])
        parts.append({
            "seat": cur.offset(to_case(board_cs(a["foot"], a["lo"]), m), cur.TOL_BOARD_XY),
            "up": cur.relief(to_case(board_cs(up_mask, a["lo"]), m)) if up_mask.any() else None,
            "up_h": up_h})
        v = a["points"]
        X, Y, Z = apply(v[:, 0], v[:, 1], v[:, 2].copy())
        pts_all.append(np.stack([X, Y, tray_h + (Z - v1.PCB_T / 2)], 1))
        print(f"  {name}: {'turned over' if flipped else 'component side up'}, "
              f"lid relief {up_h:.1f} mm above the board")
    pts = np.unique(np.round(np.concatenate(pts_all) / 0.05) * 0.05, axis=0)

    # ---- the new lid (snap step/groove identical to the printed tray's rim)
    half_t = cur.PCB_T / 2
    lid_h = half_t + max(p["up_h"] for p in parts) + cur.TOL_RELIEF_Z + cur.FLOOR
    O = cur.rounded_rect(W, H, cur.CORNER_R)
    top = tray_h + cur.RIM_H
    bead_z = top - cur.BEAD_FROM_TOP
    lid = cur.block(W, H, lid_h, 0.4, cur.EDGE_CHAMFER).translate((0, 0, tray_h))
    cuts = []
    for p in parts:
        cuts.append(cur.pocket_up(p["seat"], tray_h, half_t + cur.TOL_BOARD_Z))
        if p["up"] is not None:
            cuts.append(cur.pocket_up(p["up"], tray_h, half_t + p["up_h"] + cur.TOL_RELIEF_Z))
    step = cur.RIM_T + cur.TOL_SNAP
    cuts.append(cur.prism(cur.ring(O, step), tray_h - 1, top + 0.2))
    S = O.offset(-step, mf.JoinType.Round, 2.0, 48)
    for i in range(4):
        d = (cur.BEAD + 0.1) * (4 - i) / 4
        cuts.append(cur.prism(cur.ring(S, d), bead_z - d, bead_z + d))
    for i in range(3):
        c = 0.5 * (3 - i) / 3
        cuts.append(cur.prism(cur.ring(S, c), tray_h - 1, tray_h + c))
    lid = lid - mf.Manifold.batch_boolean(cuts, mf.OpType.Add)
    lid = cur.remove_fins(lid, tray_h, tray_h + lid_h - cur.EDGE_CHAMFER,
                          O.offset(-(step + cur.BEAD + 0.1 + cur.MIN_WALL), mf.JoinType.Round))
    assembled = lid
    printed_lid = lid.rotate((0, 180, 0)).translate((W, 0, tray_h + lid_h))

    print("collision test (real 3D boards, every component, printed tray + new lid):")
    ok = cur.collision_test(tray, printed_lid,
                            {"W": W, "H": H, "tray_h": tray_h, "lid_assembled": assembled}, pts,
                            tray_tight_ok=True)
    if not ok:
        sys.exit("collision test failed: nothing written")
    mesh = cur.to_trimesh(printed_lid)
    out = HERE / "rctree_case_lid_for_v1_tray.3mf"
    mesh.export(out)
    print(f"{out.name}: {W:.1f} x {H:.1f} x {lid_h:.1f} mm, watertight={mesh.is_watertight}")


if __name__ == "__main__":
    main()

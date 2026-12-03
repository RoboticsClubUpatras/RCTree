#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""
Build the 3D digital twin assets from the mechanical STEP assembly.

    python tools/build_twin.py [path/to/Tree_Assy.step]

The assembly is electronics/RCTree/mechanical/Tree_Assy.step (the default).

Developer-time only (needs `pip install cascadio trimesh numpy scipy`);
the app ships the results:

  rctree_app/assets/tree.glb        visible parts, centred on the tree axis, mm
  rctree_app/assets/twin_leds.json  LED anchors: pixel index -> lens position

Scene frame (mm): origin on the tree axis at the bottom of the main board,
+Z up, the main board's front (F.Cu) faces -Y, +X is right when looking at
the front. The firmware's LED map (software/firmware/geometry) uses +Y
towards the front, so scene = (x, -y, z) of the map.

Dropped from the model (invisible or replaced): copper layers and vias
(under the solder mask, ~65 % of all triangles) and the LED lenses, which
the app draws itself in the LED colours.
"""

import json
import struct
import sys
from pathlib import Path

import cascadio
import numpy as np
import trimesh
from scipy.optimize import linear_sum_assignment

HERE = Path(__file__).resolve().parent.parent
ASSETS = HERE / "rctree_app" / "assets"
LED_MAP = HERE.parent / "firmware" / "geometry" / "rctree_leds.json"

AXIS_X = 145.5        # tree axis in KiCad/assembly X
BOARD_BOTTOM_Z = 1.6  # main board bottom edge in the assembly
DROP = ("_copper", "_via", "Lense")
# The stackup sets no mask colour (KiCad default green); the STEP carries a
# very dark green that disappears on the app's dark background.
MASK_COLOR = (31, 105, 60, 255)


def make_dielectric(glb: Path) -> None:
    """glTF defaults metallicFactor to 1.0: without an environment map metal
    renders almost black. Make every material plain (non-metallic, rough)."""
    b = glb.read_bytes()
    jlen = struct.unpack("<I", b[12:16])[0]
    doc = json.loads(b[20:20 + jlen])
    for m in doc.get("materials", []):
        pbr = m.setdefault("pbrMetallicRoughness", {})
        pbr["metallicFactor"] = 0.0
        pbr["roughnessFactor"] = 0.7
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    rest = b[20 + jlen:]
    out = b[:12] + struct.pack("<I", len(js)) + b[16:20] + js + rest
    out = out[:8] + struct.pack("<I", len(out)) + out[12:]
    glb.write_bytes(out)


def main(step_path):
    raw = ASSETS / "_raw.glb"
    ASSETS.mkdir(parents=True, exist_ok=True)
    cascadio.step_to_glb(str(step_path), str(raw), 0.05, 0.5)
    sc = trimesh.load(raw)
    raw.unlink()

    # main board mid-plane (Y) from its PCB body
    main_pcb = next(n for n in sc.graph.nodes_geometry if n.startswith("RCTree_PCB"))
    T, g = sc.graph[main_pcb]
    b = trimesh.transform_points(sc.geometry[g].bounds, T) * 1000
    mid_y = float(b[:, 1].mean())

    to_scene = np.eye(4)
    to_scene[:3, :3] *= 1000.0                      # m -> mm
    to_scene[:3, 3] = [-AXIS_X, -mid_y, -BOARD_BOTTOM_Z]

    lens, keep = [], trimesh.Scene()
    for node in sc.graph.nodes_geometry:
        T, g = sc.graph[node]
        mesh = sc.geometry[g].copy()
        mesh.apply_transform(to_scene @ T)
        if node.startswith("Lense"):
            lens.append(mesh.bounds.mean(axis=0))
        if any(k in node for k in DROP):
            continue
        if "_soldermask" in node:
            mesh.visual = trimesh.visual.ColorVisuals(mesh, face_colors=MASK_COLOR)
        keep.add_geometry(mesh, node_name=node, geom_name=node)

    out = ASSETS / "tree.glb"
    keep.export(out)
    make_dielectric(out)
    faces = sum(len(m.faces) for m in keep.geometry.values())
    print(f"{out}: {out.stat().st_size / 1e6:.1f} MB, {faces} triangles, {len(lens)} LED lenses")

    # match lenses to the firmware pixel order
    leds = json.loads(LED_MAP.read_text())["leds"]
    want = np.array([[l["x"], -l["y"], l["z"]] for l in leds])
    have = np.array(lens)
    cost = np.linalg.norm(want[:, None, :] - have[None, :, :], axis=2)
    rows, cols = linear_sum_assignment(cost)
    anchors = []
    for i, j in zip(rows, cols):
        l = leds[i]
        anchors.append(dict(
            index=l["index"], name=l["name"], controller=l["controller"],
            pos=[round(float(v), 2) for v in have[j]],
            normal=[l["normal"][0], -l["normal"][1], l["normal"][2]],
            tier=l["tier"], blade=l["blade"], azimuth=l["azimuth_deg"],
            match_err_mm=round(float(cost[i, j]), 2)))
    anchors.sort(key=lambda a: a["index"])
    worst = max(a["match_err_mm"] for a in anchors)
    (ASSETS / "twin_leds.json").write_text(json.dumps(dict(units="mm", leds=anchors), indent=1))
    print(f"twin_leds.json: {len(anchors)} LEDs matched, worst offset {worst} mm")
    if worst > 3:
        sys.exit("LED matching looks wrong (offset > 3 mm)")


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[3] / "electronics/RCTree/mechanical/Tree_Assy.step"
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else default)

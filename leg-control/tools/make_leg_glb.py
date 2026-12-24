#!/usr/bin/env python3
"""Turn the STL parts exported from Fusion into web/leg.glb. Only needed again when the CAD changes.

    pip install numpy scipy networkx trimesh fast-simplification      (on a laptop, not the Pi)
    python3 tools/make_leg_glb.py ../cad/leg

The STLs are in mm, in assembly coordinates, in the pose the leg is drawn in. frame.json beside them says
where the leg sits: {"abd_axis_y": .., "outward": 1 or -1, "horn_ball_y": .., "crank_ball_y": ..}.
Each part is moved into its joint's own frame, so the page only has to turn the joints.
"""
import json
import math
import os
import sys

import fast_simplification
import numpy as np
import trimesh

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_FACES = {"base": 20000, "abd": 24000, "thigh": 30000, "shank": 24000, "horn": 8000, "foot": 6000}
PARENT = {"base": "root", "servo_abd": "root", "abd": "abd", "servo_hip": "abd", "thigh": "thigh",
          "servo_knee": "thigh", "horn": "horn", "shank": "shank", "foot": "shank"}


def side_view(x, z, turn):
    """Side-view point (x, z) after `turn` degrees counterclockwise, with y left alone."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return c * x - s * z, s * x + c * z


def main(folder):
    with open(os.path.join(ROOT, "geometry.json")) as f:
        g = json.load(f)
    with open(os.path.join(folder, "frame.json")) as f:
        frame = json.load(f)
    out, tilt = frame["outward"], g["cad_thigh_angle"]
    K, S, H = g["knee_joint"], g["knee_servo_shaft"], g["horn_tip"]
    hip = (K[0] - g["thigh"] * math.sin(math.radians(tilt)), K[1] + g["thigh"] * math.cos(math.radians(tilt)))
    horn_angle = math.degrees(math.atan2(H[1] - S[1], H[0] - S[0]))
    # joint frame -> (its origin in the side view, turn that undoes the drawn pose, distance out from the axis)
    frames = {"root": (hip, 0, 0), "abd": (hip, 0, 0), "thigh": (hip, -tilt, g["abd_offset"]),
              "shank": (K, -tilt - g["cad_knee_angle"], g["abd_offset"]), "horn": (S, -horn_angle, g["abd_offset"])}

    scene, total = trimesh.Scene(), 0
    for name, parent in PARENT.items():
        path = os.path.join(folder, name + ".stl")
        if not os.path.exists(path):
            print("%-11s missing, the page keeps its simple shape" % name)
            continue
        mesh = trimesh.load(path, force="mesh")
        mesh.merge_vertices()
        limit = MAX_FACES.get(name, 14000)
        before = len(mesh.faces)
        if before > limit:
            v, f = fast_simplification.simplify(mesh.vertices, mesh.faces, target_count=limit)
            mesh = trimesh.Trimesh(v, f)
        origin, turn, offset = frames[parent]
        x, z = side_view(mesh.vertices[:, 0] - origin[0], mesh.vertices[:, 2] - origin[1], turn)
        y = out * (mesh.vertices[:, 1] - frame["abd_axis_y"]) - offset
        mesh.vertices = np.column_stack((x, y, z))
        if out < 0:
            mesh.invert()                     # mirroring turns the faces inside out
        lo, hi = mesh.bounds
        print("%-11s %6d -> %6d faces   x %7.1f %7.1f   y %7.1f %7.1f   z %7.1f %7.1f"
              % (name, before, len(mesh.faces), lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]))
        total += len(mesh.faces)
        mesh = trimesh.graph.smooth_shade(mesh, angle=math.radians(32))
        mesh.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(name=name))
        ball = {"horn": "horn_ball_y", "shank": "crank_ball_y"}.get(name)
        extras = {"rod_y": out * (frame[ball] - frame["abd_axis_y"]) - g["abd_offset"]} if ball in frame else None
        mesh.vertex_normals                   # computed now, so they are written to the file
        scene.add_geometry(mesh, node_name=name, geom_name=name, metadata=extras)
    dest = os.path.join(ROOT, "web", "leg.glb")
    with open(dest, "wb") as f:
        f.write(trimesh.exchange.gltf.export_glb(scene, include_normals=True))
    print("%s: %d faces, %.1f MB" % (dest, total, os.path.getsize(dest) / 1e6))


if __name__ == "__main__":
    main(sys.argv[1])

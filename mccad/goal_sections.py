"""STEP-derived orthographic views and cross sections for the goal review workspace."""

import json
import sys
from pathlib import Path

import numpy as np

from .partition_preview import _read


def sections(shape, flags):
    import cadquery as cq

    from .design_guard import _bores

    views = {}
    bores = _bores(shape)
    for flag in flags:
        entry = np.asarray(flag["entry"])
        d = np.asarray(flag["direction"])
        d = d / np.linalg.norm(d)
        p = np.asarray(flag["point"])
        parallel = [
            (np.linalg.norm(np.cross(p - c, e)), e)
            for e, c, r, *_ in bores
            if abs(2 * r - flag["bore_mm"]) < 0.0002
        ]
        if not parallel:
            raise ValueError("No corresponding bore for the section.")
        axis = min(parallel, key=lambda row: abs(row[0] - flag["bore_mm"] / 2))[1]
        x = axis - d * (axis @ d)
        x /= np.linalg.norm(x)
        dia = flag["diameter_mm"]
        length = flag["distance_to_bore_mm"]
        height = length + dia * 0.76
        width = max(height * 1.75, dia * 2.6)
        start = entry - d * dia * 0.26
        vertices = [
            cq.Vector(*(start + x * a * width + d * b * height))
            for a, b in ((-0.5, 0), (0.5, 0), (0.5, 1), (-0.5, 1))
        ]
        cut = cq.Face.makeFromWires(cq.Wire.makePolygon(vertices, close=True)).intersect(shape)
        paths = []
        for face in cut.Faces():
            pts, triangles = face.tessellate(0.005, 0.08)
            v = np.array([pt.toTuple() for pt in pts]) - start
            coords = np.stack([v @ x + width / 2, v @ d], axis=-1)
            for tri in triangles:
                paths.append("M" + "L".join(f"{a:.5f},{b:.5f}" for a, b in coords[list(tri)]) + "Z")
        if not paths:
            raise ValueError("No material in this section.")
        views[flag["id"]] = {
            "width": width,
            "height": height,
            "path": "".join(paths),
            "limit": length + dia * 0.26,
            "entry": dia * 0.26,
        }
    return views


def render(source, folder):
    from .kitbot.views import renderer

    shape = _read(source)
    vertices, faces = shape.tessellate(0.03, 0.09)
    points = np.array([v.toTuple() for v in vertices])
    actor, snap = renderer(folder)
    body = actor(points, np.array(faces), "8ac8cb")
    flags = json.loads((folder / "features.json").read_text())
    # Match the parallel camera and project measured entrances into its image.
    normal = -np.asarray(flags[0]["direction"]) if flags else np.array([0, 1, 0])
    vertical = np.array([0.0, 0.0, 1.0])
    if abs(normal @ vertical) > 0.94:
        vertical = np.array([0.0, 1.0, 0.0])
    ray = normal + 0.50 * np.cross(normal, vertical) + 0.34 * vertical
    ray /= np.linalg.norm(ray)
    right = np.cross(vertical, ray)
    right /= np.linalg.norm(right)
    up = np.cross(ray, right)
    # VTK's default up is +Z. Change the basis for vertical bores.
    if vertical[2] == 0:
        matrix = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
        body = actor(points @ matrix.T, np.array(faces), "8ac8cb")
    else:
        matrix = np.eye(3)
    basis = np.stack([right, up, ray])
    projection = points @ basis.T
    center = (projection.min(axis=0) + projection.max(axis=0)) / 2
    focus = center @ basis
    span = max(np.ptp(projection[:, 1]), np.ptp(projection[:, 0]) / 2.25) * 1.17
    snap("part", [body], matrix @ focus, matrix @ ray, span, 1800, 800)
    positions = {}
    for f in flags:
        delta = (np.array(f["entry"]) - focus) @ basis.T
        positions[f["id"]] = [
            round(0.5 + delta[0] / span / 2.25, 6),
            round(0.5 - delta[1] / span, 6),
        ]
    (folder / "positions.json").write_text(json.dumps(positions))


if __name__ == "__main__":
    render(Path(sys.argv[1]), Path(sys.argv[2]))

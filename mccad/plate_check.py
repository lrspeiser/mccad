"""Reopen a selected plate, inspect the actual bores and derive the cut profile from STEP."""

import json
import math
import sys
from itertools import combinations
from pathlib import Path

import cadquery as cq
import ezdxf

from .packages import save, sha
from .study import digest


def interfaces(layout, brief):
    """Reconstruct the required shank locations independently using the two footprint axes."""
    w, h = layout["width_mm"], layout["depth_mm"]
    required = [("frame", x, y, 4) for x in (6, w - 6) for y in (6, h - 6)]
    count = layout.get("rail_bolts", 2)
    if count not in (2, 3, 4):
        raise ValueError("unknown host pattern")
    for i in range(1, count - 1):
        required.extend(
            ("frame", round(6 + (w - 12) * i / (count - 1), 3), y, 4) for y in (6, h - 6)
        )
    parts = {d["id"]: d for d in brief["devices"]}
    positions = layout["placements"]
    for p in positions:
        d = parts.pop(p["id"])
        x, y = p["x_mm"], p["y_mm"]
        orientation = p["rotation_deg"]
        if orientation not in (0, 90, 180, 270) or (orientation and not d["allow_quarter_turn"]):
            raise ValueError("unexpected device orientation")
        angle = math.radians(orientation)
        dx, dy = (
            (round(math.cos(angle)), round(math.sin(angle))),
            (-round(math.sin(angle)), round(math.cos(angle))),
        )
        width, height = d["width_mm"], d["depth_mm"]
        if orientation % 180:
            width, height = height, width
        if (p["width_mm"], p["depth_mm"]) != (width, height) or min(
            x, y, w - x - width, h - y - height
        ) < 12 - 1e-6:
            raise ValueError("device overlaps mounting rim or changed size")
        for hole in d["mounts"]:
            u, v = hole["x_mm"] - d["width_mm"] / 2, hole["y_mm"] - d["depth_mm"] / 2
            required.append(
                (
                    p["id"],
                    x + width / 2 + dx[0] * u + dy[0] * v,
                    y + height / 2 + dx[1] * u + dy[1] * v,
                    hole["shank_mm"],
                )
            )
    if parts:
        raise ValueError("device missing")
    for a, b in combinations(positions, 2):
        gaps = [
            right[axis + "_mm"] - left[axis + "_mm"] - left[length + "_mm"]
            for left, right in [(a, b), (b, a)]
            for axis, length in [("x", "width"), ("y", "depth")]
        ]
        if max(gaps) < brief["gap_mm"] - 1e-6:
            raise ValueError("insufficient equipment separation")
    return required


def check_batch(layout, brief):
    cut, sheet = layout["cut_plan"], layout["sheet"]
    w, h = layout["width_mm"], layout["depth_mm"]
    if cut["rotation_deg"] == 90:
        w, h = h, w
    for length, n, blank in (
        (sheet["width_mm"], cut["columns"], w),
        (sheet["depth_mm"], cut["rows"], h),
    ):
        used = (
            n * blank
            + (n - 1) * cut["kerf_mm"]
            + cut["reserve_per_axis_mm"]
            + 2 * cut["trim_each_edge_mm"]
        )
        if n < 1 or used > length + 1e-6:
            raise ValueError("cut layout exceeds sheet")
    capacity = cut["columns"] * cut["rows"]
    sheets = cut["sheets"]
    if not (capacity * (sheets - 1) < brief["quantity"] <= capacity * sheets):
        raise ValueError("wrong sheet count")
    if cut["subtotal_usd_cents"] != sheets * sheet["price_usd_cents"]:
        raise ValueError("wrong material cost")


def inspect(root):
    layout = json.loads((root / "layout.json").read_text())
    brief = json.loads((root / "equipment.json").read_text())
    required = interfaces(layout, brief)
    if layout.get("rail_bolts"):
        rail = cq.importers.importStep(str(root / "part-rail.step")).val()
        plane = cq.Workplane("XY").newObject(rail.Faces()).faces(">Z").val()
        cq.exporters.exportDXF(cq.Workplane("XY").newObject(plane.Wires()), str(root / "rail.dxf"))
        dxf = ezdxf.readfile(root / "rail.dxf")
        drawing = dxf.modelspace()
        actual = sorted(
            (e.dxf.center.x, e.dxf.center.y, e.dxf.radius) for e in drawing.query("CIRCLE")
        )
        expected = sorted((x, 6, 2.25) for k, x, y, _ in required if k == "frame" and y == 6)
        lines = {
            tuple(
                sorted(
                    tuple(round(v, 5) for v in pt[:2])
                    for pt in (list(e.dxf.start), list(e.dxf.end))
                )
            )
            for e in drawing.query("LINE")
        }
        w = layout["width_mm"]
        corners = [(0, 0), (0, 12), (w, 12), (w, 0)]
        edges = {tuple(sorted((corners[i - 1], corners[i]))) for i in range(4)}
        if (
            dxf.units != 4
            or lines != edges
            or len(drawing) != len(expected) + 4
            or len(actual) != len(expected)
            or any(math.dist(a, b) > 1e-5 for a, b in zip(actual, expected, strict=True))
        ):
            raise ValueError("rail DXF mismatch")
    check_batch(layout, brief)
    step = root / "part-plate.step"
    bodies = cq.importers.importStep(str(step)).solids().vals()
    if len(bodies) != 1 or not bodies[0].isValid():
        raise ValueError("expected a single valid plate")
    plate = bodies[0]
    box = plate.BoundingBox()
    t = layout["sheet"]["thickness_mm"]
    extents = (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
    if (
        max(
            abs(x - y)
            for x, y in zip(
                extents, (0, 0, 0, layout["width_mm"], layout["depth_mm"], t), strict=True
            )
        )
        > 1e-5
    ):
        raise ValueError("unexpected datum or plate dimensions")
    observed = []
    for face in plate.Faces():
        if face.geomType() == "CYLINDER":
            bounds = face.BoundingBox()
            if abs(bounds.zmin) > 1e-5 or abs(bounds.zmax - t) > 1e-5:
                raise ValueError("blind hole")
            center = face.Center()
            observed.append((center.x, center.y, face._geomAdaptor().Radius()))
    top = cq.Workplane("XY").newObject(plate.Faces()).faces(">Z").val()
    path = root / "plate.dxf"
    cq.exporters.exportDXF(cq.Workplane("XY").newObject(top.Wires()), str(path))
    drawing = ezdxf.readfile(path)
    entities = drawing.modelspace()
    circles = [(e.dxf.center.x, e.dxf.center.y, e.dxf.radius) for e in entities.query("CIRCLE")]
    edges = {
        tuple(sorted(tuple(round(a, 6) for a in (p.x, p.y)) for p in (e.dxf.start, e.dxf.end)))
        for e in entities.query("LINE")
    }
    w, d = layout["width_mm"], layout["depth_mm"]
    corners = [(0, 0), (w, 0), (w, d), (0, d)]
    outline = {tuple(sorted((corners[i - 1], corners[i]))) for i in range(4)}
    if drawing.units != 4 or edges != outline or len(entities) != 4 + len(required):
        raise ValueError("DXF outline or units mismatch")
    remaining = observed.copy()
    errors, fits = [], []
    for (device, x, y, pin), hole in zip(required, layout["holes"], strict=True):
        if device != hole["device"] or pin != hole["shank_mm"]:
            raise ValueError("wrong mounting interface")
        r = hole["diameter_mm"] / 2
        for group in (remaining, circles):
            u, v, radius = min(group, key=lambda item: math.dist(item, (x, y, r)))
            group.remove((u, v, radius))
            errors.append(max(math.hypot(x - u, y - v), abs(radius - r)))
            fits.append(radius - pin / 2 - brief["radial_allowance_mm"] - math.hypot(x - u, y - v))
        errors.append(math.hypot(x - hole["x_mm"], y - hole["y_mm"]))
    if remaining or circles:
        raise ValueError("extra holes")
    web = min(
        min(min(x, y, w - x, d - y) - r for x, y, r in observed),
        min(
            math.dist((a, b), (u, v)) - r - s for (a, b, r), (u, v, s) in combinations(observed, 2)
        ),
    )
    save(
        root,
        "inspection.json",
        {
            "step_sha256": sha(step),
            "dxf_sha256": sha(path),
            "layout_sha256": digest(layout),
            "through_holes": len(observed),
            "max_error_mm": max(errors),
            "min_radial_fit_mm": round(min(fits), 8),
            "min_web_mm": round(web - 2 * brief["radial_allowance_mm"], 8),
        },
    )


if __name__ == "__main__":
    inspect(Path(sys.argv[1]))

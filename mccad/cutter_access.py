"""Planar reach of a round cutter inside STEP openings, independent of the CAM toolpath."""

import math
from typing import Annotated

from pydantic import Field

Diameter = Annotated[float, Field(ge=0.01, le=1000)]
AREA_EPS = 1e-6


def single_offset(wire, distance):
    loops = wire.offset2D(distance)
    if len(loops) != 1 or not loops[0].IsClosed() or not loops[0].isValid():
        raise ValueError("Offset is empty, split or invalid")
    return loops[0]


def access(wire, diameter):
    import cadquery as cq

    blank = cq.Face.makeFromWires(wire)
    area = blank.Area()
    if not blank.isValid() or not math.isfinite(area) or area <= AREA_EPS:
        raise ValueError("Opening has invalid area")
    edges = wire.Edges()
    if len(edges) == 1 and edges[0].geomType() == "CIRCLE":
        size = 2 * edges[0].radius()
        fits = size + 1e-8 >= diameter
        return {
            "kind": "circle",
            "diameter_mm": size,
            "opening_mm2": area,
            "residual_mm2": 0 if fits else area,
            "passed": fits,
        }
    if any(e.geomType() not in {"CIRCLE", "LINE"} for e in edges):
        raise ValueError("Only circular and straight boundaries supported")
    radius = diameter / 2
    # A tool center can reach the inward offset. Expand the region by the same
    # radius to recover the material a disk could sweep inside the original loop.
    inner = single_offset(wire, -radius)
    centers = cq.Face.makeFromWires(inner)
    if (
        not centers.isValid()
        or not 0 < centers.Area() < area
        or centers.cut(blank).Area() > AREA_EPS
    ):
        raise ValueError("Inward offset is not contained in the opening")
    swept = cq.Face.makeFromWires(single_offset(inner, radius))
    if not swept.isValid() or swept.cut(blank).Area() > AREA_EPS:
        raise ValueError("Tool footprint escapes the opening")
    leftover = blank.cut(swept)
    missed = leftover.Area()
    if not math.isfinite(missed) or abs(area - swept.Area() - missed) > AREA_EPS:
        raise ValueError("Opening area does not balance")
    return {
        "kind": "profile",
        "opening_mm2": area,
        "residual_mm2": missed,
        "regions": [
            {"center_mm": list(f.Center().toTuple()), "area_mm2": f.Area()}
            for f in leftover.Faces()
        ],
        "passed": missed <= AREA_EPS,
    }


def cutter_check(shape, diameter):
    from .solids import extents

    top = extents(shape)[5]
    rows = []
    for face in shape.Faces():
        if (
            face.geomType() != "PLANE"
            or face.normalAt().z < 1 - 1e-9
            or abs(face.Center().z - top) > 1e-6
        ):
            continue
        for wire in face.innerWires():
            if len(rows) >= 128:
                raise ValueError("Choose a part with at most 128 top openings")
            try:
                row = access(wire, diameter)
            except (ValueError, RuntimeError, IndexError, ArithmeticError) as exc:
                row = {"kind": "unresolved", "reason": str(exc)[:180], "passed": False}
            rows.append({"bounds_mm": list(extents(wire)), **row})
    return {
        "diameter_mm": diameter,
        "area_epsilon_mm2": AREA_EPS,
        "scope": "Round cutter in top XY openings only. Depth, holder, entry, workholding and actual toolpaths are unchecked.",
        "openings": rows,
        "passed": bool(rows) and all(r["passed"] for r in rows),
    }

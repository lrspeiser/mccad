"""Inspect the exported cover mechanism and produce poses, travel evidence and a simulator."""

import json
import sys
from math import dist, isclose
from pathlib import Path

import cadquery as cq

from .access import Access
from .joints import HEAD_MM, PITCH_MM
from .motion import sweep, swept_bounds
from .packages import save
from .sequence import access_sequence
from .solids import extents
from .travel import Motion
from .travel_check import pose_steps, reopen, transform, volume

TOL = 1e-5


def cylinders(shape, pivot):
    radii = []
    for face in shape.Faces():
        if face.geomType() == "CYLINDER":
            surface = face._geomAdaptor()
            axis = surface.Axis()
            p = axis.Location()
            if dist([p.X(), p.Y()], pivot) < TOL and abs(axis.Direction().Z()) > 1 - 1e-10:
                radii.append(surface.Radius())
    if not radii:
        raise ValueError("no cylindrical bearing at the specified pivot")
    return radii


def inspect(objects, pivot):
    # Only the circular sleeve and the bolt inside the bore can overlap the leaf in Z.
    b = {k: extents(s) for k, s in objects.items()}
    z0, z1 = b["leaf"][2], b["leaf"][5]
    for key, box in b.items():
        if key not in ("leaf", "sleeve", "bolt") and box[2] < z1 - TOL and box[5] > z0 + TOL:
            raise ValueError("fixed part enters sweep slab: " + key)
    radius = min(cylinders(objects["leaf"], pivot))
    sleeve = max(cylinders(objects["sleeve"], pivot))
    for key in ("bolt", "thrust", "retainer", "lower", "nut", "frame"):
        cylinders(objects[key], pivot)
    # A circular plug inscribed in the bore must be empty and the fixed material
    # throughout that slab must fit inside the smaller coaxial cylinder.
    height = z1 - z0

    def plug(r):
        return cq.Solid.makeCylinder(r, height, (*pivot, z0))

    if volume(objects["leaf"].intersect(plug(radius))) > 1e-6:
        raise ValueError("obstructed pivot bore")
    if (
        abs(b["thrust"][5] - z0) > TOL
        or abs(b["sleeve"][2] - z0) > TOL
        or abs(b["sleeve"][5] - b["retainer"][2]) > TOL
        or abs(b["retainer"][5] - b["bolt"][5] + HEAD_MM) > TOL
        or abs(b["frame"][5] - b["thrust"][2]) > TOL
        or abs(b["lower"][5] - b["frame"][2]) > TOL
        or abs(b["nut"][5] - b["lower"][2]) > TOL
        or b["nut"][2] - b["bolt"][2] < PITCH_MM - TOL
    ):
        raise ValueError("unseated pivot")
    for key in ["sleeve", "bolt"]:
        shape = objects[key]
        x, y, _, u, v, _ = b[key]
        slab = cq.Solid.makeBox(u - x + 2, v - y + 2, height, (x - 1, y - 1, z0))
        if volume(shape.intersect(slab).cut(plug(sleeve))) > 1e-6:
            raise ValueError("pivot intrusion")
    return {"radial_clearance_mm": radius - sleeve, "end_play_mm": b["retainer"][2] - z1}


def check(root):
    case = json.loads((root / "motion-case.json").read_text())
    spec = Access.model_validate(case["requirement"])
    plan = json.loads((root / "plan.json").read_text())
    p = case["design"]
    pivot, turn = p["pivot_mm"], p["travel_deg"]
    parts, objects = reopen(root, plan)
    report = inspect(objects, pivot)
    x, y, _, u, v, _ = extents(objects["leaf"])
    footprint = [x, y, u, v]
    if dist(footprint, spec.footprint) > TOL:
        raise ValueError("incorrect leaf footprint")
    aperture = cq.Solid.makeBox(spec.opening_width_mm, spec.opening_depth_mm, 40, (0, 0, -20))
    if volume(objects["frame"].intersect(aperture)) > 1e-6 or not isclose(
        volume(objects["leaf"].intersect(aperture)),
        spec.opening_width_mm * spec.opening_depth_mm * p["gauge_mm"],
        abs_tol=1e-5,
    ):
        raise ValueError("service aperture blocked or incompletely covered")
    for name in ["frame", "leaf"]:
        face = cq.Workplane("XY").newObject(parts[name].Faces()).faces(">Z").val()
        cq.exporters.exportDXF(
            cq.Workplane("XY").newObject(face.Wires()), str(root / f"{name}.dxf")
        )
    request = Motion(
        joint={"kind": "hinge", "axis": [0, 0, 1], "pivot_mm": [*pivot, 0], "travel_deg": turn},
        frame="swing",
        duration_s=spec.duration_s,
        clearance_mm=spec.min_clearance_mm,
        keepouts=[
            {
                "name": k.name,
                "origin_mm": [k.x_mm, k.y_mm, 0],
                "size_mm": [k.width_mm, k.depth_mm, 40],
            }
            for k in spec.keepouts
        ],
    )
    poses, summary, posed = pose_steps(root, objects, plan, request)
    report.update(
        version="motion.v1",
        moving=["leaf"],
        pivot_mm=pivot,
        axis=[0, 0, 1],
        travel_deg=turn,
        pose_interferences=sum(len(p["interferences"]) for p in poses),
        poses=poses,
        dynamics=summary,
        obstacles={},
        swept_bounds_mm=swept_bounds(footprint, pivot, turn),
        scope="Nominal rigid turn, clearance of rectangular XY envelope against vertical keepouts. Simulator contacts disabled.",
    )
    for k in spec.keepouts:
        row = sweep(footprint, pivot, turn, k.box, spec.min_clearance_mm)
        prism = cq.Solid.makeBox(k.width_mm, k.depth_mm, 40, (k.x_mm, k.y_mm, 0))
        row.update(closed_mm=objects["leaf"].distance(prism), open_mm=posed["leaf"].distance(prism))
        if "at_deg" in row:
            leaf = transform(objects["leaf"], request.joint, row["at_deg"] / turn)
            row["actual_overlap_mm3"] = volume(leaf.intersect(prism))
            row["actual_gap_mm"] = leaf.distance(prism)
        report["obstacles"][k.name] = row
    report["access_gap_mm"] = round(
        min(shape.distance(aperture) for key, shape in posed.items() if key != "frame"), 6
    )
    save(root, "motion.json", report)
    save(root, "sequence.json", access_sequence(plan, report))


if __name__ == "__main__":
    check(Path(sys.argv[1]))

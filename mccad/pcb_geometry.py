"""Build STEP from KiCad outline and drills and verify the placed electromechanical fit."""

import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq

from .assembly_assets import glb, summary
from .assembly_edit import Pose
from .cad_reopen import reopen
from .exchange import mesh, transform
from .packages import save, sha
from .solids import extents, readback

BOARD = "pcb_board"


def point(xy, datum):
    return cq.Vector(xy[0] - datum[0], datum[1] - xy[1], 0)


def board_wires(board, datum):
    wires, edges = [], []
    for row in board["outline"]:
        points = [point(pair, datum) for pair in row["points"]]
        kind = row["kind"]
        if kind == "gr_circle":
            a, b = points
            wires.append(cq.Wire.makeCircle((b - a).Length, a, cq.Vector(0, 0, 1)))
        elif kind == "gr_line":
            edges.append(cq.Edge.makeLine(*points))
        elif kind == "gr_arc":
            edges.append(cq.Edge.makeThreePointArc(*points))
        else:
            if kind == "gr_rect":
                a, c = points
                points = [a, cq.Vector(c.x, a.y, 0), c, cq.Vector(a.x, c.y, 0)]
            wires.append(cq.Wire.makePolygon(points, close=True))
    if edges:
        wires.extend(cq.Wire.combine(edges, tol=1e-5))
    if any(not wire.IsClosed() or not wire.isValid() for wire in wires):
        raise ValueError("KiCad Edge.Cuts must form closed, valid loops")
    return sorted(wires, key=lambda row: cq.Face.makeFromWires(row).Area(), reverse=True)


def board_solid(board, datum):
    outer, *voids = board_wires(board, datum)
    length = cq.Vector(0, 0, board["thickness_mm"])
    sheet = cq.Solid.extrudeLinear(outer, voids, length)
    if not sheet.isValid() or sheet.Volume() <= 0:
        raise ValueError("Expected one valid KiCad board perimeter with interior cutouts")
    bores, missing = [], []
    for hole in board["drills"]:
        x, y, _ = point(hole["at_mm"], datum).toTuple()
        if not sheet.isInside((x, y, length.z / 2), 1e-6):
            missing.append({"ref": hole["ref"], "at_mm": hole["at_mm"]})
            continue
        size = hole["size_mm"]
        if len(size) == 1 or math.isclose(size[0], size[1], abs_tol=1e-8):
            bore = cq.Solid.makeCylinder(size[0] / 2, length.z + 2, (x, y, -1))
        else:
            width, height = size
            angle = hole["angle_deg"] + (90 if height > width else 0)
            bore = (
                cq.Workplane("XY", origin=(x, y, -1))
                .slot2D(max(size), min(size), angle)
                .extrude(length.z + 2)
                .val()
            )
        bores.append(bore)
    if bores:
        sheet = sheet.cut(*bores)
    parts = sheet.Solids()
    if len(parts) != 1 or not parts[0].isValid():
        raise ValueError("PCB bores split the laminate or produce invalid geometry")
    return parts[0], missing


def box(center, size):
    origin = [center[i] - size[i] / 2 for i in range(3)]
    return cq.Solid.makeBox(*size, pnt=tuple(origin))


def envelope_frame(board, spec, datum):
    ref = spec["ref"]
    row = board["components"].get(ref)
    if not row:
        raise ValueError(f"Missing footprint {ref} for the declared envelope")
    size = spec["size_mm"]
    x, y, z = spec["offset_mm"]
    back = row["layer"] == "B.Cu"
    h = size[2]
    center = (x, -y if back else y, -z - h / 2 if back else board["thickness_mm"] + z + h / 2)
    loc = cq.Location(point(row["at_mm"], datum), (0, 0, 1), row["angle_deg"])
    access = spec["access"]
    if not access:
        return loc, center, size, None
    axis = 0 if access["direction"].endswith("x") else 1
    side = 1 if access["direction"][0] == "+" else -1
    if back and axis == 1:
        side *= -1
    return loc, center, size, (axis, side)


def component_solids(board, envelopes, datum):
    bodies, corridors = {}, {}
    for spec in envelopes:
        name = "pcb_" + spec["ref"]
        loc, center, size, direction = envelope_frame(board, spec, datum)
        bodies[name] = box(center, size).moved(loc)
        if direction:
            access = spec["access"]
            axis, side = direction
            size, offset = list(size), list(center)
            offset[axis] += side * (size[axis] + access["travel_mm"]) / 2
            size[axis] = access["travel_mm"]
            for i in set(range(3)) - {axis}:
                size[i] += 2 * access["clearance_mm"]
            corridors[name] = box(offset, size).moved(loc)
    return bodies, corridors


def overlap(first, second):
    a, b = extents(first), extents(second)
    if any(a[i + 3] <= b[i] + 1e-7 or b[i + 3] <= a[i] + 1e-7 for i in range(3)):
        return 0.0
    result = first.intersect(second)
    if not result.isValid():
        raise ValueError("Unresolved exact fit intersection")
    return sum(abs(solid.Volume()) for solid in result.Solids())


def mounting_result(declared, board, mechanical, frame, datum):
    result = []
    for spec in declared:
        row = {"hole": spec["hole"], "occurrence": spec["occurrence"], "passed": False}
        holes = [
            hole
            for hole in board["drills"]
            if hole["ref"] == spec["hole"] and len(hole["size_mm"]) == 1
        ]
        if len(holes) != 1 or spec["occurrence"] not in mechanical:
            result.append(row | {"reason": "Select one round drill and a placed mechanical pin"})
            continue
        hole = holes[0]
        pin = mechanical[spec["occurrence"]].moved(frame.inverse)
        a, b, z, c, d, top = extents(pin)
        diameter = (c - a + d - b) / 2
        center = point(hole["at_mm"], datum)
        offset = math.hypot(center.x - (a + c) / 2, center.y - (b + d) / 2)
        radial_gap = (hole["size_mm"][0] - diameter) / 2 - offset
        round_pin = math.isclose(c - a, d - b, abs_tol=1e-5) and math.isclose(
            pin.Volume(), math.pi * (diameter / 2) ** 2 * (top - z), rel_tol=1e-6
        )
        engagement = min(top, board["thickness_mm"]) - max(z, 0)
        result.append(
            row
            | {
                "offset_mm": offset,
                "radial_gap_mm": radial_gap,
                "engagement_mm": engagement,
                "passed": round_pin
                and engagement > 1e-6
                and radial_gap >= spec["min_radial_gap_mm"] - 1e-7,
            }
        )
    return result


def deliver(root, objects, kinds, *, basename="assembly"):
    assembly = cq.Assembly(name="mccad_ecad_review")
    for name, shape in objects.items():
        assembly.add(shape, name=name)
    step = root / f"{basename}.step"
    assembly.export(str(step))
    observed = readback(step, objects)
    tree = {"source": sha(step), "definitions": {}, "instances": []}
    colors = {
        "board": [0.09, 0.49, 0.31, 1],
        "component": [0.73, 0.52, 0.24, 1],
        "mechanical": [0.25, 0.43, 0.57, 1],
        "cable": [0.10, 0.57, 0.63, 1],
        "plug": [0.87, 0.56, 0.21, 1],
    }
    with TemporaryDirectory(dir=root) as temp:
        cache = Path(temp)
        for i, (name, shape) in enumerate(observed.items()):
            key = f"body{i}"
            tree["definitions"][key] = {
                "kind": "Solid",
                "valid": True,
                "rgba": colors[kinds[name]],
                "triangles": mesh(cache, key, shape),
            }
            tree["instances"].append(
                {
                    "id": name,
                    "ref": key,
                    "names": [name],
                    "matrix": transform(cq.Location()),
                    "bounds": extents(shape),
                }
            )
        check = summary(cache, tree)
        if check["unmeshed_occurrences"]:
            raise ValueError("Review meshes are incomplete")
        glb(cache, tree, root / f"{basename}.glb")
    return check


def run(root):
    data = json.loads((root / "ecad-input.json").read_text())
    board, options = data["board"], data["options"]
    datum = options["board_datum_mm"]
    bare, missing = board_solid(board, datum)
    bare.exportStep(str(root / "board.step"))
    bare = readback(root / "board.step", {BOARD: bare})[BOARD]
    if data["mechanical"]:
        _, mechanical = reopen(root, data["mechanical"]["kind"])
        (root / "assembly.step").rename(root / "mechanical.step")
    else:
        mechanical = {}
    frame = Pose.model_validate(options["board_pose"]).location()
    components, corridors = component_solids(board, options["envelopes"], datum)
    ecad = {
        BOARD: bare.moved(frame),
        **{key: shape.moved(frame) for key, shape in components.items()},
    }
    if set(ecad) & mechanical.keys():
        raise ValueError("Review geometry uses a reserved PCB occurrence name")
    issues = [
        {"code": "drill_outside_laminate", "occurrences": [BOARD], "ref": row["ref"]}
        for row in missing
    ]
    for name, shape in ecad.items():
        for other, candidate in mechanical.items():
            volume = overlap(shape, candidate)
            if volume > 1e-6:
                issues.append(
                    {
                        "code": "solid_interference",
                        "occurrences": [name, other],
                        "overlap_mm3": volume,
                    }
                )
    for name, corridor in corridors.items():
        for other, candidate in (mechanical | ecad).items():
            if other == name:
                continue
            volume = overlap(corridor.moved(frame), candidate)
            if volume > 1e-6:
                issues.append(
                    {
                        "code": "connector_access_blocked",
                        "occurrences": [name, other],
                        "overlap_mm3": volume,
                    }
                )
    mounting = mounting_result(options["mounts"], board, mechanical, frame, datum)
    issues.extend(
        {
            "code": "mounting_hole_mismatch",
            "occurrences": [BOARD, row["occurrence"]],
            "ref": row["hole"],
        }
        for row in mounting
        if not row["passed"]
    )
    for name, shape in components.items():
        for other, candidate in ({BOARD: bare} | components).items():
            if other == name or other in components and other < name:
                continue
            volume = overlap(shape, candidate)
            if volume > 1e-6:
                issues.append(
                    {
                        "code": "pcb_component_interference",
                        "occurrences": [name, other],
                        "overlap_mm3": volume,
                    }
                )
    kinds = (
        dict.fromkeys(mechanical, "mechanical")
        | dict.fromkeys(components, "component")
        | {BOARD: "board"}
    )
    check = deliver(root, mechanical | ecad, kinds)
    save(
        root,
        "ecad-fit.json",
        {
            "status": "conflict" if issues else "clear",
            "issues": issues,
            "mounting": mounting,
            "board": {
                "volume_mm3": bare.Volume(),
                "bounds_mm": extents(bare),
                "sha256": sha(root / "board.step"),
            },
            "mechanical": data["mechanical"],
            "mapping": options,
            "viewer": check,
            "checked_envelopes": list(components),
            "assembly_step_sha256": sha(root / "assembly.step"),
        },
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        run(folder)
    except (ValueError, ArithmeticError) as exc:
        save(folder, "ecad-fit.json", {"diagnostic": str(exc)})

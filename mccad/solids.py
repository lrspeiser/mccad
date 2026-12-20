"""Isolated OCCT worker. Input is a server-compiled graph, never user code."""

import csv
import json
import math
import sys
from itertools import combinations
from pathlib import Path

import cadquery as cq
import numpy as np
import OCP
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.gp import gp_Trsf

from .enclosure import Enclosure, estimates
from .feature_stack import cut, evaluate_stack, solid
from .formed_solid import FORMED, SHEET, flat_pattern
from .formed_solid import build as build_formed
from .mass_math import assembly_moments, solid_moments


def sketch_wire(segments, points, z):
    def vertex(name):
        return cq.Vector(*points[name], z)

    edges = []
    for segment in segments:
        start = vertex(segment["start"])
        end = vertex(segment["end"])
        if segment["kind"] == "line":
            edges.append(cq.Edge.makeLine(start, end))
        else:
            edges.append(cq.Edge.makeThreePointArc(start, vertex(segment["via"]), end))
    wire = cq.Wire.assembleEdges(edges)
    if not wire.IsClosed() or not wire.isValid():
        raise ValueError("SKETCH_WIRE: require one valid closed wire")
    if any(abs(value) > 5000.000001 for value in extents(wire)):
        raise ValueError("SKETCH_RANGE: profile passes outside +/- 5 m")
    face = cq.Face.makeFromWires(wire)
    if not face.isValid() or face.Area() <= 0:
        raise ValueError("SKETCH_FACE: require one valid interior without self-intersection")
    return wire


def evaluate(features, order, sketch_points=None, evidence=None):
    shapes = {}
    for name in order:
        op = features[name]
        match op["op"]:
            case "box":
                body = cq.Solid.makeBox(*op["size"], pnt=tuple(op["origin"]))
            case "cylinder":
                body = cq.Solid.makeCylinder(op["radius"], op["height"], pnt=tuple(op["origin"]))
            case "cylinder_y":
                body = cq.Solid.makeCylinder(
                    op["radius"], op["height"], pnt=tuple(op["origin"]), dir=(0, 1, 0)
                )
            case "extrude_yz":
                body = (
                    cq.Workplane("YZ", origin=(op["x"], 0, 0))
                    .polyline(op["profile"])
                    .close()
                    .extrude(op["height"])
                    .val()
                )
            case "extrude_xz":
                # CadQuery XZ faces have a negative Y normal.
                body = (
                    cq.Workplane("XZ", origin=(0, op["y"], 0))
                    .polyline(op["profile"])
                    .close()
                    .extrude(-op["height"])
                    .val()
                )
            case "extrude":
                body = (
                    cq.Workplane("XY", origin=(0, 0, op["z"]))
                    .polyline([tuple(p) for p in op["profile"]])
                    .close()
                    .extrude(op["height"])
                    .val()
                )
            case "rectangle_extrude":
                body = (
                    cq.Workplane("XY", origin=tuple(op["origin"]))
                    .rect(*op["size"], centered=False)
                    .extrude(op["height"])
                    .val()
                )
            case "sketch_extrude":
                wire = sketch_wire(op["path"]["segments"], (sketch_points or {})[name], op["z"])
                body = cq.Solid.extrudeLinear(wire, [], (0, 0, op["height"]))
            case "regular_prism":
                angle = math.pi / op["sides"]
                radius = op["across_flats"] / (2 * math.cos(angle))
                points = [
                    (radius * math.cos((2 * i + 1) * angle), radius * math.sin((2 * i + 1) * angle))
                    for i in range(op["sides"])
                ]
                body = (
                    cq.Workplane("XY", origin=tuple(op["origin"]))
                    .polyline(points)
                    .close()
                    .extrude(op["height"])
                    .val()
                )
            case "fuse":
                body = shapes[op["left"]].fuse(shapes[op["right"]]).clean()
            case "intersect":
                body = shapes[op["left"]].intersect(shapes[op["right"]]).clean()
            case "cut":
                body = cut(shapes[op["stock"]], shapes[op["tool"]], name)
            case "mirror":
                plane = op["plane"]
                point = tuple(op["offset"] if axis not in plane else 0 for axis in "xyz")
                body = shapes[op["source"]].mirror(plane.upper(), point)
            case "feature_stack":
                body, report = evaluate_stack(op, shapes)
                if evidence is not None:
                    evidence[name] = report
            case operation if operation in FORMED:
                body = build_formed(op, name)
                if any(abs(value) > 5000.000001 for value in extents(body)):
                    raise ValueError(f"FORMED_RANGE: {name}: geometry exceeds +/- 5 m")
            case _:
                raise ValueError("unsupported operation")
        shapes[name] = solid(body, name)
    return shapes


def collisions(objects, *, moving=None):
    """Cull by bounds. Surface contact is permitted, positive common volume is not."""
    bounds = {k: shape.BoundingBox() for k, shape in objects.items()}
    conflicts = []
    for a, b in combinations(objects, 2):
        # A single driven joint moves its entire subtree as one rigid body.
        if moving is not None and ((a in moving) == (b in moving)):
            continue
        left, right = bounds[a], bounds[b]
        if any(
            getattr(side, axis + "max") <= getattr(other, axis + "min") + 1e-7
            for side, other in [(left, right), (right, left)]
            for axis in "xyz"
        ):
            continue
        common = objects[a].intersect(objects[b])
        if not common.isValid():
            raise ValueError(f"UNRESOLVED_INTERSECTION: {a}, {b}")
        volume = sum(abs(s.Volume()) for s in common.Solids())
        if volume > 1e-6:
            conflicts.append({"a": a, "b": b, "volume_mm3": volume})
    return conflicts


def properties(objects, graph):
    entries = {}
    for name, shape in objects.items():
        part = graph["occurrences"][name]["part"]
        density = graph["parts"][part]["density_kg_m3"]
        entries[name] = {"part": part, **solid_moments(shape, density)}
    return {**assembly_moments(entries.values()), "occurrences": entries}


def location(pose):
    matrix = pose.get("rotation", np.eye(3))
    transform = gp_Trsf()
    transform.SetValues(
        *(float(v) for row, t in zip(matrix, pose["origin"], strict=True) for v in (*row, t))
    )
    return cq.Location(transform)


def grouping(graph, parts, root, solved=None):
    # The STEP tree uses local poses. Collision and mass workers use compiled world poses.
    def assemble(name):
        group = cq.Assembly(name=name or "mccad")
        for key, occ in graph["occurrences"].items():
            if occ.get("frame") == name:
                group.add(parts[occ["part"]], name=key, loc=location((solved or {}).get(key, occ)))
        for key, spec in graph.get("frames", {}).items():
            if spec.get("parent") == name:
                child = assemble(key)
                child.export(str(root / f"group-{key}.step"))
                group.add(child, loc=location(spec))
        return group

    return assemble(None)


def extents(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, b, False, False)
    return b.Get()


def orthogonal_extents(bounds, rotation, origin):
    """Transform exact bounds through a signed permutation of coordinate axes."""
    rotation = np.asarray(rotation)
    axes = np.abs(rotation)
    if not (
        np.allclose(axes, np.round(axes), atol=1e-12, rtol=0)
        and np.allclose(axes.sum(axis=1), 1, atol=1e-12, rtol=0)
        and np.allclose(axes.sum(axis=0), 1, atol=1e-12, rtol=0)
    ):
        raise ValueError("expected axis-aligned rotation")
    lo, hi = np.asarray(bounds).reshape(2, 3)
    center = rotation @ ((lo + hi) / 2) + origin
    half = axes @ ((hi - lo) / 2)
    return np.r_[center - half, center + half]


def readback(path, objects):
    observed = {}
    solids = cq.importers.importStep(str(path)).solids().vals()
    if len(solids) != len(objects) or not all(s.isValid() for s in solids):
        raise ValueError("ASSEMBLY_READBACK: invalid solids or count")
    for name, shape in objects.items():
        for index, s in enumerate(solids):
            if (
                math.isclose(s.Volume(), shape.Volume(), rel_tol=1e-6)
                and (s.Center() - shape.Center()).Length < 1e-5
                and np.allclose(extents(s), extents(shape), rtol=0, atol=1e-5)
                and np.allclose(
                    cq.Shape.matrixOfInertia(s),
                    cq.Shape.matrixOfInertia(shape),
                    rtol=1e-6,
                    atol=max(1e-6, shape.Volume() * 1e-7),
                )
            ):
                observed[name] = solids.pop(index)
                break
        else:
            raise ValueError(f"ASSEMBLY_READBACK: misplaced or distorted {name}")

    return observed


def verify_enclosure(s, objects, result):
    analytic = estimates(s)
    for name, shape in objects.items():
        part = result["occurrences"][name]["part"]
        if not math.isclose(shape.Volume(), analytic["part_mm3"][part], rel_tol=1e-7):
            raise ValueError(f"unexpected volume for {name}")
    if not math.isclose(result["mass_g"], analytic["mass_g"], rel_tol=1e-7):
        raise ValueError("unexpected mass")
    vertical_drop(s, objects["base"])
    return {
        "connector_center_x_mm": objects["j1"].Center().x,
        "port_clearance_mm": s.clearance_mm,
        "board_vertical_insertion": True,
        "assembly_order": ["base", "populated PCB with J1", "board screws", "lid", "lid screws"],
    }


def vertical_drop(s, base):
    # Check vertical travel through the open tray before the lid is fitted.
    x, _, z = s.board_origin
    drop = cq.Solid.makeBox(12, 14, s.height_mm, pnt=(x + s.port_x_mm - 6, -2, z + 1.6))
    board = cq.Solid.makeBox(60, 40, s.height_mm, pnt=(x, 6, z))
    for swept in [drop, board]:
        if collisions({"sweep": swept, "base": base}):
            raise ValueError("BLOCKED_INSERTION")


def produce(root: Path):
    plan = json.loads((root / "plan.json").read_text())
    graph = plan["model"]
    stack_evidence = {}
    solids = evaluate(graph["features"], plan["order"], plan.get("sketch_points"), stack_evidence)
    parts = {}
    flats = []
    for name, part in graph["parts"].items():
        shape = solids[part["body"]]
        parts[name] = shape
        cq.exporters.export(shape, str(root / f"part-{name}.step"))
        feature = graph["features"][part["body"]]
        if feature["op"] in SHEET:
            flats.append(flat_pattern(root / f"flat-{name}.dxf", name, feature))
    if flats:
        (root / "flat-patterns.json").write_text(json.dumps({"parts": flats}, indent=2) + "\n")
    assy = grouping(graph, parts, root, plan.get("kinematics", {}).get("local_poses"))
    objects = {}
    material_file = root / "materials.json"
    materials = json.loads(material_file.read_text()) if material_file.exists() else None
    densities = {key: part["density_kg_m3"] for key, part in graph["parts"].items()}
    if materials:
        densities.update(
            {key: lock["material"]["density_kg_m3"] for key, lock in materials["parts"].items()}
        )
    with (root / "bom.csv").open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(
            [
                "occurrence",
                "part",
                "density_kg_m3",
                "x_mm",
                "y_mm",
                "z_mm",
                "frame",
                *[f"r{i}{j}" for i in range(3) for j in range(3)],
            ]
        )
        for name, occ in graph["occurrences"].items():
            part = occ["part"]
            pose = plan.get("placements", {}).get(name, occ)
            objects[name] = parts[part].moved(location(pose))
            if occ.get("role", "product") != "product":
                continue
            writer.writerow(
                [
                    name,
                    part,
                    densities[part],
                    *pose["origin"],
                    occ.get("frame", ""),
                    *np.array(pose.get("rotation", np.eye(3))).flat,
                ]
            )
    result = properties(objects, graph)
    if plan.get("profile_rules"):
        from .profiles import measure_walls

        result["profile_walls"] = measure_walls(plan["profile_rules"], solids)
    if stack_evidence:
        result["feature_stacks"] = stack_evidence
    result["interferences"] = collisions(objects)
    result["cadquery"] = cq.__version__
    result["ocp"] = OCP.__version__
    source = json.loads((root / "source.json").read_text())
    if source["kind"] == "enclosure.v1":
        result["interfaces"] = verify_enclosure(Enclosure.model_validate(source), objects, result)
    if source["kind"] in ("enclosure.v1", "instrument.v1"):
        prefix = "case_" if source["kind"] == "instrument.v1" else ""
        for name in ["pcb", "lid"]:
            section = cq.Workplane("XY").newObject(parts[prefix + name].Faces())
            face = section.faces(">Z").val()
            cq.exporters.exportDXF(
                cq.Workplane("XY").newObject(face.Wires()), str(root / f"{name}.dxf")
            )
    step = root / "assembly.step"
    assy.export(str(step))
    observed = readback(step, objects)
    result["bounds_mm"] = {key: extents(value) for key, value in observed.items()}
    refs = {
        k: v["role"]
        for k, v in graph["occurrences"].items()
        if v.get("role", "product") != "product"
    }
    if refs:
        result["reference_roles"] = refs
        if len(refs) == len(observed):
            raise ValueError("A study needs a product occurrence")
    if plan.get("study_pose"):
        result["study_pose"] = plan["study_pose"]
    if source["kind"] == "instrument.v1":
        from .assembly_view import overview
        from .installed_check import inspect
        from .instrument import Instrument

        spec = Instrument.model_validate(source)
        result["interfaces"] = inspect(spec, observed, plan, result)
        (root / "assembly.svg").write_text(overview(spec, observed, result["mass_g"]))

    if materials:
        from .mass_worker import measure
        from .packages import save, sha

        definitions = {name: row["part"] for name, row in graph["occurrences"].items()}
        report = measure(
            {k: v for k, v in observed.items() if k not in refs},
            {k: v for k, v in definitions.items() if k not in refs},
            densities,
            materials["parts"],
            materials["max_mass_g"],
            parts,
        )
        save(root, "mass.json", report | {"version": "mass.v1", "step_sha256": sha(step)})
        for key in ("mass_g", "weight_n", "center_mm", "inertia_g_mm2"):
            result[key] = report[key]
        result["occurrences"] = {
            row["id"]: {key: row[key] for key in ("part", "mass_g", "center_mm", "inertia_g_mm2")}
            for row in report["occurrences"]
        }
    if refs:
        result.update(
            assembly_moments([row for k, row in result["occurrences"].items() if k not in refs])
        )
    if (root / "design-check-plan.json").is_file():
        from .design_checks import DesignChecks, run_checks

        spec = DesignChecks.model_validate_json((root / "design-check-plan.json").read_bytes())
        result["design_checks"] = run_checks(root, parts, observed, result["mass_g"], spec)
    for name, shape in parts.items():
        cq.exporters.export(shape, str(root / f"part-{name}.stl"))
    result["step_verified_solids"] = len(objects)
    (root / "properties.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    try:
        produce(Path(sys.argv[1]))
    except ValueError as exc:
        print(str(exc)[:500], file=sys.stderr)
        sys.exit(2)

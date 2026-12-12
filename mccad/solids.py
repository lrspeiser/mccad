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

from .enclosure import Enclosure, estimates
from .study import G


def evaluate(features, order):
    shapes = {}
    for name in order:
        op = features[name]
        match op["op"]:
            case "box":
                body = cq.Solid.makeBox(*op["size"], pnt=tuple(op["origin"]))
            case "cylinder":
                body = cq.Solid.makeCylinder(op["radius"], op["height"], pnt=tuple(op["origin"]))
            case "fuse":
                body = shapes[op["left"]].fuse(shapes[op["right"]]).clean()
            case "cut":
                stock = shapes[op["stock"]]
                body = stock.cut(shapes[op["tool"]]).clean()
                if body.Volume() >= stock.Volume() - 1e-9:
                    raise ValueError(f"EMPTY_CUT: {name}")
            case _:
                raise ValueError("unsupported operation")
        solids = body.Solids()
        if len(solids) != 1 or not body.isValid() or solids[0].Volume() <= 0:
            raise ValueError(f"EXPECTED_ONE_VALID_SOLID: {name}")
        shapes[name] = solids[0]
    return shapes


def collisions(objects):
    """Cull by bounds. Surface contact is permitted, positive common volume is not."""
    bounds = {k: shape.BoundingBox() for k, shape in objects.items()}
    conflicts = []
    for a, b in combinations(objects, 2):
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
        rho = graph["parts"][part]["density_kg_m3"] * 1e-6
        entries[name] = {
            "part": part,
            "mass_g": shape.Volume() * rho,
            "center_mm": list(shape.Center().toTuple()),
            "inertia_g_mm2": (np.array(cq.Shape.matrixOfInertia(shape)) * rho).tolist(),
        }
    mass = sum(e["mass_g"] for e in entries.values())
    center = sum(e["mass_g"] * np.array(e["center_mm"]) for e in entries.values()) / mass
    tensor = np.zeros((3, 3))
    for e in entries.values():
        d = e["center_mm"] - center
        tensor += np.array(e["inertia_g_mm2"]) + e["mass_g"] * (
            d.dot(d) * np.eye(3) - np.outer(d, d)
        )
    if not np.isfinite(tensor).all() or np.linalg.eigvalsh(tensor).min() <= 0:
        raise ValueError("invalid inertia tensor")
    return {
        "mass_g": mass,
        "weight_n": mass * G / 1000,
        "center_mm": center.tolist(),
        "inertia_g_mm2": tensor.tolist(),
        "occurrences": entries,
    }


def readback(path, objects):
    solids = cq.importers.importStep(str(path)).solids().vals()
    if len(solids) != len(objects) or not all(s.isValid() for s in solids):
        raise ValueError("ASSEMBLY_READBACK: invalid solids or count")
    for name, shape in objects.items():
        for index, s in enumerate(solids):
            if (
                math.isclose(s.Volume(), shape.Volume(), rel_tol=1e-6)
                and (s.Center() - shape.Center()).Length < 1e-5
            ):
                solids.pop(index)
                break
        else:
            raise ValueError(f"ASSEMBLY_READBACK: misplaced or distorted {name}")


def verify_enclosure(s, objects, result):
    analytic = estimates(s)
    for name, shape in objects.items():
        part = result["occurrences"][name]["part"]
        if not math.isclose(shape.Volume(), analytic["part_mm3"][part], rel_tol=1e-7):
            raise ValueError(f"unexpected volume for {name}")
    if not math.isclose(result["mass_g"], analytic["mass_g"], rel_tol=1e-7):
        raise ValueError("unexpected mass")
    # Check vertical travel through the open tray before the lid is fitted.
    x, _, z = s.board_origin
    drop = cq.Solid.makeBox(12, 14, s.height_mm, pnt=(x + s.port_x_mm - 6, -2, z + 1.6))
    board = cq.Solid.makeBox(60, 40, s.height_mm, pnt=(x, 6, z))
    for swept in [drop, board]:
        if collisions({"sweep": swept, "base": objects["base"]}):
            raise ValueError("BLOCKED_INSERTION")
    return {
        "connector_center_x_mm": objects["j1"].Center().x,
        "port_clearance_mm": s.clearance_mm,
        "board_vertical_insertion": True,
        "assembly_order": ["base", "populated PCB with J1", "board screws", "lid", "lid screws"],
    }


def produce(root: Path):
    plan = json.loads((root / "plan.json").read_text())
    graph = plan["model"]
    solids = evaluate(graph["features"], plan["order"])
    assy = cq.Assembly(name="mccad")
    parts = {}
    for name, part in graph["parts"].items():
        shape = solids[part["body"]]
        parts[name] = shape
        cq.exporters.export(shape, str(root / f"part-{name}.step"))
        cq.exporters.export(shape, str(root / f"part-{name}.stl"))
    objects = {}
    with (root / "bom.csv").open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["occurrence", "part", "density_kg_m3", "x_mm", "y_mm", "z_mm"])
        for name, occ in graph["occurrences"].items():
            part = occ["part"]
            objects[name] = parts[part].translate(tuple(occ["origin"]))
            assy.add(objects[name], name=name)
            writer.writerow([name, part, graph["parts"][part]["density_kg_m3"], *occ["origin"]])
    result = properties(objects, graph)
    result["interferences"] = collisions(objects)
    result["cadquery"] = cq.__version__
    result["ocp"] = OCP.__version__
    source = json.loads((root / "source.json").read_text())
    if source["kind"] == "enclosure.v1":
        result["interfaces"] = verify_enclosure(Enclosure.model_validate(source), objects, result)
        for name in ["pcb", "lid"]:
            section = cq.Workplane("XY").newObject(parts[name].Faces())
            face = section.faces(">Z").val()
            cq.exporters.exportDXF(
                cq.Workplane("XY").newObject(face.Wires()), str(root / f"{name}.dxf")
            )
    step = root / "assembly.step"
    assy.export(str(step))
    readback(step, objects)
    result["step_verified_solids"] = len(objects)
    (root / "properties.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    produce(Path(sys.argv[1]))

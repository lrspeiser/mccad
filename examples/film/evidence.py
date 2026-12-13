"""Rebuild the published lab design, then deliberately mix revisions to test fault detection."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from math import dist
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cadquery as cq

from mccad.installed_check import bores_in, inspect
from mccad.packages import save, sha
from mccad.revisions import prepare
from mccad.solids import collisions, evaluate, extents, location, readback
from mccad.synthesis import Synthesize, rank

LAB = Path(__file__).parents[1] / "installed" / "results" / "lab.zip"


def edges(solid):
    result = []
    for edge in solid.Edges():
        steps = 1 if edge.geomType() == "LINE" else 64
        result.append([list(edge.positionAt(i / steps).toTuple()) for i in range(steps + 1)])
    return result


def rebuild(root):
    root.mkdir(exist_ok=True, parents=True)
    with ZipFile(LAB) as archive:
        manifest = json.loads(archive.read("manifest.json"))

        def get(name):
            data = archive.read(name)
            if sha256(data).hexdigest() != manifest["sha256"][name]:
                raise ValueError("archive hash mismatch")
            return data

        job = json.loads(get("brief.json"))
        plan = json.loads(get("plan.json"))
        actual = json.loads(get("decision.json"))
        props = json.loads(get("properties.json"))
        (root / "assembly.step").write_bytes(get("assembly.step"))
    task = Synthesize.model_validate(job).requirement
    earlier = task.model_copy(update={"thermal_reserve_c": 0.0})
    designs = []
    for spec in [earlier, task]:
        choices, screen = rank(spec)
        choice = choices[0]
        source, compiled = prepare(spec.source(choice))
        designs.append(
            {
                "housing_mm": [
                    getattr(source.housing, k + "_mm") for k in ("width", "depth", "height")
                ],
                "predicted_c": source.metrics()["surface_c"],
                "screen_passed": screen["screen_passed"],
                "evaluated": screen["evaluated"],
                "reserve_c": spec.thermal_reserve_c,
                "id": choice.id,
            }
        )
        if spec == earlier:
            old = compiled
    if (
        choice.id != actual["selected"]
        or plan["model"] != compiled["model"]
        or plan["placements"] != compiled["placements"]
    ):
        raise ValueError("recompiled design no longer matches the published lab package")
    model = plan["model"]
    f = model["features"]
    bodies = evaluate(f, plan["order"])
    expected = {
        key: bodies[model["parts"][occ["part"]]["body"]].moved(location(plan["placements"][key]))
        for key, occ in model["occurrences"].items()
    }
    objects = readback(root / "assembly.step", expected)
    result = inspect(source, objects, plan, props)
    if result["obstructions"] or collisions(objects):
        raise ValueError("reimported assembly failed fit checks")
    # Freeze the earlier plate only. The solver normally regenerates it with each enclosure.
    prior = evaluate(old["model"]["features"], old["order"])
    stale = prior[old["model"]["parts"]["plate"]["body"]].moved(
        location(old["placements"]["plate"])
    )
    cq.exporters.export(stale, str(root / "earlier-plate.step"))
    stale = cq.importers.importStep(str(root / "earlier-plate.step")).solids().val()
    fixed = objects["plate"]
    mixed = objects | {"plate": stale}
    clashes = collisions(mixed)
    try:
        inspect(source, mixed, plan, props)
    except ValueError as exc:
        rejection = str(exc)
    else:
        raise ValueError("stale plate accepted")
    rows = []
    overlap = []
    for joint in result["joints"]:
        key = joint["id"] + "_bolt"
        xy = joint["axis_mm"]
        hole = min(bores_in(stale), key=lambda point: dist(point, xy))
        common = objects[key].intersect(stale)
        overlap.extend(common.Solids())
        rows.append(
            {
                "bolt": key,
                "earlier_hole_mm": list(hole),
                "required_axis_mm": xy,
                "miss_mm": dist(hole, xy),
                "stale_overlap_mm3": common.Volume(),
                "corrected_overlap_mm3": objects[key].intersect(fixed).Volume(),
                "corrected_axis_error_mm": joint["axis_error_mm"],
            }
        )
    if len(clashes) != len(rows) or any(
        r["stale_overlap_mm3"] <= 0 or r["corrected_overlap_mm3"] > 1e-6 for r in rows
    ):
        raise ValueError("fault injection did not behave as expected")
    cq.exporters.export(cq.Compound.makeCompound(overlap), str(root / "interference.step"))
    cq.exporters.export(fixed, str(root / "corrected-plate.step"))
    # A physical section of the real plate and bolt, viewed along the screw axis.
    joint = rows[0]
    x, y = joint["required_axis_mm"]
    crop = cq.Solid.makeBox(18, 12, 1, (x - 12, y - 5, 2))
    for name, obj in [
        ("stale", stale),
        ("fixed", fixed),
        ("shank", objects[joint["bolt"]]),
        ("clash", objects[joint["bolt"]].intersect(stale)),
    ]:
        section = obj.intersect(crop).translate((-x + 3, -y - 1, -2))
        cq.exporters.export(section, str(root / f"{name}.stl"))
    pose = location(plan["frame_poses"]["unit_1"]).inverse
    local = {
        k.removeprefix("unit_1_"): v.moved(pose)
        for k, v in objects.items()
        if k.startswith("unit_1_")
    }
    gap = local["j1"].distance(local["base"])
    lid_gap = local["j1"].distance(local["lid"])
    scene = {
        name: bodies["case_" + name]
        for name in [
            "blank",
            "tray",
            "open_port",
            "join_3",
            "join_7",
            "foot_3_body",
            "pocket",
            "notch",
            "substrate",
            "drill_3",
            "cover",
            "lid_with_tab",
            "clear_3",
        ]
    }
    for name in [
        "base",
        "pcb",
        "r1",
        "r2",
        "j1",
        "lid",
        *(f"board_screw_{i}" for i in range(4)),
        *(f"lid_screw_{i}" for i in range(4)),
    ]:
        scene["unit_" + name] = local[name]
    for name, shape in scene.items():
        cq.exporters.export(shape, str(root / f"{name}.stl"))
    for name in ("blank", "tray", "open_port", "join_3", "join_7", "foot_3_body"):
        cq.exporters.export(scene[name], str(root / f"{name}.step"))
    for key in (
        "plate",
        "case_base",
        "case_lid",
        "case_pcb",
        "case_connector",
        "case_chip",
        "case_screw",
        "m4_screw",
        "m4_washer",
        "m4_nut",
    ):
        cq.exporters.export(bodies[model["parts"][key]["body"]], str(root / f"part-{key}.stl"))
    save(
        root,
        "edges.json",
        {
            k: edges(scene[k])
            for k in [
                "blank",
                "tray",
                "open_port",
                "join_7",
                "foot_3_body",
                "pocket",
                "notch",
                "unit_pcb",
                "unit_lid",
            ]
        },
    )
    save(root, "plan.json", plan)
    counts = Counter(o["part"] for o in model["occurrences"].values())
    all_parts = {}
    for name, part in model["parts"].items():
        seen = set()

        def visit(key, seen=seen):
            if key in seen:
                return
            seen.add(key)
            for k in ("tool", "stock", "left", "right"):
                if k in f[key]:
                    visit(f[key][k])

        visit(part["body"])
        shape = bodies[part["body"]]
        all_parts[name] = {
            "quantity": counts[name],
            "final_feature": part["body"],
            "operations": [k for k in plan["order"] if k in seen],
            "size_mm": [b - a for a, b in zip(extents(shape)[:3], extents(shape)[3:], strict=True)],
            "volume_mm3": shape.Volume(),
        }
    proof = {
        "archive_sha256": sha(LAB),
        "assembly_step_sha256": sha(root / "assembly.step"),
        "history": {
            "actual_finalist_attempts": len(actual["attempts"]),
            "designs": designs,
            "target_c": task.circuit.max_surface_c - task.thermal_reserve_c,
        },
        "operations": dict(Counter(o["op"] for o in f.values())),
        "parts": all_parts,
        "diagnostic": {
            "scope": "Deliberate mixed-revision test. The original run regenerated the mounting pattern automatically.",
            "rejection": rejection,
            "joints": rows,
            "interferences": clashes,
            "total_overlap_mm3": sum(c["volume_mm3"] for c in clashes),
        },
        "corrected": {
            "step_solids": len(objects),
            "obstructions": result["obstructions"],
            "interferences": collisions(objects),
            "verified_vertical_drops": sum(int(u["pcb_vertical_drop"]) for u in result["units"]),
            "connector_to_base_mm": gap,
            "connector_to_lid_mm": lid_gap,
            "bolt_to_plate_radial_mm": f["tool_4"]["radius"] - f["m4_shank"]["radius"],
        },
    }
    save(root, "evidence.json", proof)
    with ZipFile(root / "inspection.zip", "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
        for path in [root / "evidence.json", root / "plan.json", *sorted(root.glob("*.step"))]:
            z.write(path, path.name)
    print(proof["history"], proof["corrected"], rejection, rows[0], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    rebuild(p.parse_args().root)

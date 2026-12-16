"""Assemble measured STEP occurrences, check interfaces and compare drive predictions."""

import json
import shutil
import sys
from itertools import permutations, product
from pathlib import Path

import mujoco
import numpy as np
import scipy

from .cad_reopen import reopen
from .mass_math import G, assembly_moments, solid_moments
from .packages import save, sha
from .pcb_geometry import deliver
from .robot_compare import RobotInputs, RobotMission
from .robot_sim import simulate
from .solids import collisions, extents


def load(root, info):
    kind = info["source"]["kind"]
    robot = RobotInputs.model_validate({k: v for k, v in info.items() if k != "source"})
    _, placed = reopen(root, kind)
    native = (
        json.loads((root / "properties.json").read_text())["occurrences"]
        if kind == "native"
        else {}
    )
    entries = {}
    for key, obj in placed.items():
        if len(obj.Solids()) != 1 or obj.Volume() <= 1e-8:
            raise ValueError(f"Expected a closed solid for {key}")
        if key in robot.mass_override_kg:
            entries[key] = solid_moments(obj, robot.mass_override_kg[key] * 1e9 / obj.Volume())
        elif kind == "native":
            entries[key] = native[key]
        else:
            entries[key] = solid_moments(obj, robot.density_kg_m3)
    return robot, placed, entries


def unattached(mount, members, objects):
    """Require a continuous chain of physical contacts to the receiving part."""
    pending = set(members)
    queue = [mount]
    boxes = {k: objects[k].BoundingBox() for k in [mount, *members]}
    while queue and pending:
        k = queue.pop()
        a = boxes[k]
        for j in sorted(pending):
            b = boxes[j]
            if any(
                getattr(u, axis + "max") + 0.001 < getattr(v, axis + "min")
                for u, v in ((a, b), (b, a))
                for axis in "xyz"
            ):
                continue
            if objects[k].distance(objects[j]) <= 0.001:
                pending.remove(j)
                queue.append(j)
    return sorted(pending)


def evaluate(root, index, host, donor, task):
    a, objects, props = host
    b, moving, entries = donor
    m, n = a.module, b.module
    hybrid = a.id != b.id
    failures = []
    name = f"candidate-{index}"
    case = {
        "id": name,
        "frame": a.id,
        "module": b.id if n else None,
        "hybrid": hybrid,
        "failures": failures,
        "passed": False,
    }
    if hybrid:
        if m.interface != n.interface:
            failures.append("interface mismatch")
            return case
        objects = {k: v for k, v in objects.items() if k not in m.members}
        props = {k: props[k] for k in objects}
        if objects.keys() & set(n.members):
            failures.append("duplicate occurrence IDs")
            return case
        delta = np.array(m.datum_mm) - n.datum_mm
        case["translation_mm"] = delta.tolist()
        for k in n.members:
            objects[k] = moving[k].translate(tuple(delta))
            props[k] = entries[k] | {
                "center_mm": (np.array(entries[k]["center_mm"]) + delta).tolist()
            }
    bounds = np.array([extents(s) for s in objects.values()])
    size = bounds[:, 3:].max(axis=0) - bounds[:, :3].min(axis=0)
    case.update(
        width_mm=float(size[0]),
        depth_mm=float(size[1]),
        height_mm=float(size[2]),
        solids=len(objects),
    )
    if task.max_width_mm and size[0] > task.max_width_mm + 1e-5:
        failures.append("width")
    if m:
        target = extents(objects[n.target])[5] - a.center_mm[2]
        if task.min_target_top_mm and target < task.min_target_top_mm - 1e-5:
            failures.append("target height")
        mount = objects[m.mount]
        distances = {k: objects[k].distance(mount) for k in n.seats or n.members}
        gap = (max if n.seats else min)(distances.values())
        case.update(target_top_mm=target, seat_gap_mm=gap, seat_count=len(n.seats))
        loose = unattached(m.mount, n.members, objects)
        case["disconnected_members"] = loose
        if loose:
            failures.append("disconnected members")
        if gap > 0.001:
            failures.append("unseated module")
    conflicts = collisions(objects)
    case["collision_count"] = len(conflicts)
    case["collisions"] = conflicts[:6]
    if conflicts:
        failures.append("interference")
    extra = a.drive.extra_mass_per_corner_kg
    all_masses = list(props.values())
    if extra:
        for x, y in product((-1, 1), repeat=2):
            point = np.array(a.center_mm) + [
                x * a.track_mm / 2,
                y * a.wheelbase_mm / 2,
                a.drive.extra_mass_height_mm,
            ]
            all_masses.append(
                {
                    "center_mm": point.tolist(),
                    "mass_g": 1000 * extra,
                    "inertia_g_mm2": np.zeros((3, 3)),
                }
            )
    mass = assembly_moments(all_masses)
    kg = mass["mass_g"] / 1000
    x, y, z = np.array(mass["center_mm"]) - a.center_mm
    yaw = mass["inertia_g_mm2"][2][2] * 1e-9 + kg * (x * x + y * y) * 1e-6
    case.update(mass_kg=kg, center_mm=mass["center_mm"], yaw_inertia_kg_m2=float(yaw))
    if task.max_mass_kg and kg > task.max_mass_kg:
        failures.append("mass")
    supported = z > 0 and abs(y) < a.wheelbase_mm / 2 and abs(x) < a.track_mm / 2
    if not supported:
        failures.append("outside support footprint")
    elif (
        not conflicts and not case.get("disconnected_members") and "unseated module" not in failures
    ):
        case.update(
            acceleration_limit_mps2=float(G * (a.wheelbase_mm / 2 + y) / z),
            brake_limit_mps2=float(G * (a.wheelbase_mm / 2 - y) / z),
            side_limit_mps2=float(G * (a.track_mm / 2 - abs(x)) / z),
        )
        simulate(root, name, case, a, task)
    kinds = {
        k: ("component" if k == n.target else "board") if n and k in n.members else "mechanical"
        for k in objects
    }
    deliver(root, objects, kinds, basename=name)
    case.update(
        step_file=name + ".step",
        viewer_file=name + ".glb",
        step_sha256=sha(root / (name + ".step")),
        passed=not failures,
    )
    return case


def run(root, sources):
    data = json.loads((root / "inputs.json").read_text())
    robots = [load(sources / str(i), row) for i, row in enumerate(data["robots"])]
    task = RobotMission.model_validate(data["mission"])
    pairs = [(a, a) for a in robots]
    if data["hybrids"]:
        pairs.extend(permutations([a for a in robots if a[0].module], 2))
    cases = [evaluate(root, i, a, b, task) for i, (a, b) in enumerate(pairs, 1)]
    eligible = sorted(
        (c for c in cases if c["passed"]),
        key=lambda c: (
            -c["drive_passes"],
            c["sprint"]["scipy_s"] + c["turn"]["scipy_s"],
            c["mass_kg"],
            c["id"],
        ),
    )
    selected = eligible[0] if eligible else cases[0]
    for suffix in ("step", "glb"):
        shutil.copyfile(root / f"{selected['id']}.{suffix}", root / f"assembly.{suffix}")
    ranking = [c["id"] for c in eligible]
    if ranking and selected["hybrid"]:
        parents = {c["frame"]: c for c in cases if not c["hybrid"]}
        selected["relative_to_parents"] = {}
        for key in (selected["frame"], selected["module"]):
            parent = parents[key]
            selected["relative_to_parents"][key] = {
                "resolved": parent["failures"],
                "delta_kg": selected["mass_kg"] - parent["mass_kg"],
                "delta_width_mm": selected["width_mm"] - parent["width_mm"],
                "delta_top_mm": selected["target_top_mm"] - parent["target_top_mm"],
            }
    save(
        root,
        "robot-comparison.json",
        {
            "cases": cases,
            "ranking": ranking,
            "recommendation": ranking[0] if ranking else None,
            "display": selected["id"],
            "mission": data["mission"],
            "engines": {"mujoco": mujoco.__version__, "scipy": scipy.__version__},
            "drive_trials": sum(c.get("drive_trials", 0) for c in cases),
            "criteria": "Meet all nominal gates first. Prefer more passing drive trials out of 75, then shorter summed times, then lower mass. If none pass, show the first parent for review.",
            "scope": "Predictions for aligned four-corner drivetrains. Sprint and turn start separately at rest and finish at speed. Ideal braking, grip and tip estimates. No steering transients, joint strength, game scoring or physical validation.",
        },
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))

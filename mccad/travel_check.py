"""Reopen the actual CAD and bound travel between samples. Runs in the geometry worker."""

import json
import math
import sys
from itertools import product
from pathlib import Path

import cadquery as cq
import numpy as np

from . import dynamics
from .packages import save, sha
from .solids import collisions, extents, location, properties, readback
from .travel import Hinge, Motion

EPS = 1e-6


def reopen(root, plan):
    parts = {}
    for key in plan["model"]["parts"]:
        shapes = cq.importers.importStep(str(root / f"part-{key}.step")).solids().vals()
        if len(shapes) != 1 or not shapes[0].isValid():
            raise ValueError("expected one valid part solid")
        parts[key] = shapes[0]
    expected = {
        k: parts[o["part"]].moved(location(plan["placements"][k]))
        for k, o in plan["model"]["occurrences"].items()
    }
    return parts, readback(root / "assembly.step", expected)


def volume(shape):
    if not shape.isValid():
        raise ValueError("invalid Boolean result")
    return sum(abs(s.Volume()) for s in shape.Solids())


def transform(shape, joint, fraction):
    if not fraction:
        return shape
    axis = np.array(joint.axis)
    if isinstance(joint, Hinge):
        return shape.rotate(
            tuple(joint.pivot_mm), tuple(joint.pivot_mm + axis), joint.travel_deg * fraction
        )
    return shape.translate(tuple(axis * joint.travel_mm * fraction))


def pose_steps(root, objects, plan, request):
    moving = request.resolve(plan)
    poses = []
    joint = request.joint
    for t, name in ((0, "assembly.step"), (0.5, "half.step"), (1, "open.step")):
        step = root / name
        posed = objects.copy()
        if t:
            assembly = cq.Assembly(name="pose")
            for key, shape in objects.items():
                if key in moving:
                    posed[key] = transform(shape, joint, t)
                assembly.add(posed[key], name=key)
            assembly.export(str(step))
            posed = readback(step, posed)
        group = properties({k: posed[k] for k in moving}, plan["model"])
        if not t:
            dynamics.export(root, plan, group, request)
        poses.append(
            {
                "fraction": t,
                "q_si": joint.end_si * t,
                "file": name,
                "sha256": sha(step),
                "center_mm": group["center_mm"],
                "interferences": collisions(posed),
            }
        )
    summary = dynamics.replay(root)
    for pose, center in zip(poses, summary["centers_mm"], strict=True):
        pose["com_error_mm"] = math.dist(pose["center_mm"], center)
        if pose["com_error_mm"] > 1e-4:
            raise ValueError("STEP pose disagrees with rigid body")
    return poses, summary, posed


def radius(shape, joint):
    if not isinstance(joint, Hinge):
        return 0
    box = extents(shape)
    corners = product(*zip(box[:3], box[3:], strict=True))
    return max(
        float(np.linalg.norm(np.cross(np.array(p) - joint.pivot_mm, joint.axis))) for p in corners
    )


def check_pairs(objects, moving, request, budget=4096):
    """Prove separation over a normalized path or report the first failing pair."""
    joint = request.joint
    turn = isinstance(joint, Hinge)
    travel = joint.travel_deg if turn else joint.travel_mm
    obstacles = {
        "keepout." + k.name: cq.Solid.makeBox(*k.size_mm, tuple(k.origin_mm))
        for k in request.keepouts
    }
    stationary = {k: s for k, s in objects.items() if k not in moving}
    report = {
        "status": "clear",
        "witness": None,
        "query_count": 0,
        "unit": "deg" if turn else "mm",
        "pairs": [],
        "budget": budget,
        "required_gap_mm": request.clearance_mm,
    }
    # Relative poses inside each rigid group cannot change. Cross-group pairs
    # require positive clearance. Every part must also clear external keepouts.
    for key in sorted(objects):
        mobile = key in moving
        others = (stationary | obstacles) if mobile else obstacles
        r = radius(objects[key], joint)
        for other, target in others.items():
            pair = [key, other]
            intervals = []
            row = {"pair": pair, "intervals": intervals}
            report["pairs"].append(row)
            stack = [(0.0, 1.0), (1.0, 1.0), (0.0, 0.0)] if mobile else [(0.0, 0.0)]
            while stack:
                start, end = stack.pop()
                mid = (start + end) / 2
                width = end - start
                if report["query_count"] >= budget or (0 < width < 2**-22):
                    report.update(
                        status="unresolved",
                        witness={"pair": pair, "range": [start * travel, end * travel]},
                    )
                    return report
                report["query_count"] += 1
                shape = transform(objects[key], joint, mid)
                measured = shape.distance(target)
                if not math.isfinite(measured) or measured < 0:
                    raise ArithmeticError("invalid separation")
                if measured < request.clearance_mm:
                    report.update(
                        status="blocked",
                        witness={
                            "pair": pair,
                            "at": mid * travel,
                            "gap_mm": measured,
                            "overlap_mm3": volume(shape.intersect(target)),
                        },
                    )
                    return report
                if not width:
                    row["end_mm" if mid else "start_mm"] = measured
                    continue
                displacement = (
                    2 * r * math.sin(abs(joint.end_si) * width / 4)
                    if turn
                    else abs(travel) * width / 2
                )
                lower = measured - displacement - EPS
                if lower >= request.clearance_mm:
                    intervals.append(
                        {
                            "from": start * travel,
                            "to": end * travel,
                            "gap_bound_mm": lower,
                            "mid_gap_mm": measured,
                        }
                    )
                else:
                    stack.extend([(mid, end), (start, mid)])
    return report


def check(root):
    request = Motion.model_validate_json((root / "motion-case.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    moving = request.resolve(plan)
    _, objects = reopen(root, plan)
    report = check_pairs(objects, moving, request)
    poses, summary, _ = pose_steps(root, objects, plan, request)
    for pose in poses:
        if pose["interferences"] and report["status"] != "blocked":
            hit = pose["interferences"][0]
            report.update(
                status="blocked",
                witness={
                    "pair": [hit["a"], hit["b"]],
                    "gap_mm": 0,
                    "overlap_mm3": hit["volume_mm3"],
                    "at": pose["fraction"]
                    * (
                        request.joint.travel_deg
                        if isinstance(request.joint, Hinge)
                        else request.joint.travel_mm
                    ),
                },
            )
    save(
        root,
        "motion.json",
        report
        | {
            "version": "travel.v1",
            "moving": moving,
            "dynamics": summary,
            "poses": poses,
            "scope": "Nominal rigid geometry. All cross-group and keepout pairs require clearance. Intra-group contact is allowed without penetration.",
        },
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]))

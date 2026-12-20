"""Reopen the actual CAD and bound travel between samples. Runs in the geometry worker."""

import json
import math
import sys
import time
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
    secondary = request.secondary(plan)
    poses = []
    joint = request.joint
    for t, name in ((0, "assembly.step"), (0.5, "half.step"), (1, "open.step")):
        step = root / name
        posed = objects.copy()
        if t:
            assembly = cq.Assembly(name="pose")
            for key, shape in objects.items():
                if key in moving:
                    posed[key] = transform(
                        shape,
                        joint,
                        t * (1 + request.extra_travel_mm / joint.travel_mm)
                        if key in secondary
                        else t,
                    )
                assembly.add(posed[key], name=key)
            assembly.export(str(step))
            posed = readback(step, posed)
        group = properties({k: posed[k] for k in moving}, plan["model"])
        if not t and not secondary:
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
    if secondary:
        return (
            poses,
            {"scope": "Prescribed coupled slides, no actuator or dynamic prediction"},
            posed,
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


def sweep_box(bounds, joint, factor, radius_mm):
    if not factor:
        return bounds
    if isinstance(joint, Hinge):
        # For a rigid rotation the maximum displacement from the initial point
        # is twice its distance to the axis. Preserve any fixed axial coordinate.
        delta = [
            2 * radius_mm * math.sqrt(sum(joint.axis[j] ** 2 for j in range(3) if i != j))
            for i in range(3)
        ]
        return [v + (-1 if i < 3 else 1) * delta[i % 3] for i, v in enumerate(bounds)]
    v = [x * joint.travel_mm * factor for x in joint.axis]
    return [a + (min if i < 3 else max)(0, v[i % 3]) for i, a in enumerate(bounds)]


def separation(a, b):
    return math.hypot(*(max(a[i] - b[i + 3], b[i] - a[i + 3], 0) for i in range(3))) - EPS


def coaxial(shape, joint):
    """All boundary faces must be invariant about the supplied hinge axis."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    if not isinstance(joint, Hinge):
        return False
    found = False
    for face in shape.Faces():
        kind = face.geomType()
        surf = BRepAdaptor_Surface(face.wrapped)
        if kind == "CYLINDER":
            axis = surf.Cylinder().Axis()
            if (
                np.linalg.norm(
                    np.cross(np.array(axis.Location().Coord()) - joint.pivot_mm, joint.axis)
                )
                > 1e-9
            ):
                return False
            found = True
        elif kind == "PLANE":
            axis = surf.Plane().Axis()
        else:
            return False
        if np.linalg.norm(np.cross(axis.Direction().Coord(), joint.axis)) > 1e-12:
            return False
    return found


def linear_fit(mobile, fixed, joint, factor, mate):
    """A cylindrical rail swept through a sleeve remains a longer cylinder.
    Require positive running clearance and full axial engagement at both ends.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    if isinstance(joint, Hinge):
        return None
    for rail, sleeve, amount in ((fixed, mobile, -factor), (mobile, fixed, factor)):
        faces = rail.Faces()
        if sorted(f.geomType() for f in faces) != ["CYLINDER", "PLANE", "PLANE"]:
            continue
        cylinder = BRepAdaptor_Surface(
            next(f for f in faces if f.geomType() == "CYLINDER").wrapped
        ).Cylinder()
        axis = np.array(joint.axis)
        if np.linalg.norm(np.cross(cylinder.Axis().Direction().Coord(), axis)) > 1e-12:
            continue
        pole = np.array(cylinder.Axis().Location().Coord())

        def interval(shape, pole=pole, axis=axis):
            box = extents(shape)
            dots = [
                float(np.dot(np.array(pt) - pole, axis))
                for pt in product(*zip(box[:3], box[3:], strict=True))
            ]
            return min(dots), max(dots)

        start, end = interval(rail)
        low, high = interval(sleeve)
        stroke = joint.travel_mm * amount
        if low < start + max(stroke, 0) - EPS or high > end + min(stroke, 0) + EPS:
            continue
        radius_mm = cylinder.Radius()
        if not math.isclose(
            abs(rail.Volume()), math.pi * radius_mm**2 * (end - start), rel_tol=1e-8
        ):
            continue
        proxy = cq.Solid.makeCylinder(
            radius_mm,
            end - start + abs(stroke),
            tuple(pole + axis * (start + min(stroke, 0))),
            tuple(axis),
        )
        gap = proxy.distance(sleeve)
        if (
            gap > EPS
            and mate.min_gap_mm - EPS <= gap <= mate.max_gap_mm + EPS
            and volume(proxy.intersect(sleeve)) == 0
        ):
            return gap
    return None


def supported_contact(a, b, joint, mate):
    # A proof by a separating plane fixed throughout the relative motion.
    i = "xyz".index(mate.normal)
    if isinstance(joint, Hinge):
        if any(v != 0 for j, v in enumerate(joint.axis) if i != j):
            return False
    elif joint.axis[i] != 0:
        return False
    gap = max(a[i] - b[i + 3], b[i] - a[i + 3])
    return -1e-9 <= gap <= mate.max_gap_mm + 1e-9


def check_pairs(objects, moving, request, budget=None, *, secondary=(), resume=(), progress=None):
    """Certify the relative sweep of every pair, including changes between nested stages."""
    joint = request.joint
    turn = isinstance(joint, Hinge)
    travel = joint.travel_deg if turn else joint.travel_mm
    obstacles = {
        "keepout." + k.name: cq.Solid.makeBox(*k.size_mm, tuple(k.origin_mm))
        for k in request.keepouts
    }
    all_shapes = objects | obstacles
    bounds = {k: extents(s) for k, s in all_shapes.items()}
    radii = {k: radius(objects[k], joint) for k in moving}
    speeds = {k: 0.0 for k in all_shapes}
    speeds.update(dict.fromkeys(moving, 1.0))
    for k in secondary:
        speeds[k] += request.extra_travel_mm / travel
    mates = {frozenset((m.first, m.second)): m for m in request.contacts}
    if any(
        m.first not in objects or m.second not in objects or speeds[m.first] == speeds[m.second]
        for m in mates.values()
    ):
        raise ValueError("Select two existing parts on different motion groups for each contact")
    pairs = [
        (k, b)
        for k in sorted(objects)
        for b in sorted(all_shapes)
        if b in obstacles or speeds[k] > speeds[b]
    ]
    # For signed relative motion choose the mobile part before a fixed obstacle.
    pairs = [(b, k) if speeds[k] == 0 and b in objects else (k, b) for k, b in pairs]
    budget = budget or request.query_budget
    start_time = time.monotonic()
    report = {
        "solver": "sweep.v2",
        "status": "clear",
        "witness": None,
        "query_count": 0,
        "unit": "deg" if turn else "mm",
        "pairs": [],
        "budget": budget,
        "required_gap_mm": request.clearance_mm,
        "certified_pairs": 0,
        "total_pairs": len(pairs),
        "remaining_pairs": len(pairs),
        "culled": 0,
        "mates": [],
    }

    milestones = {int(len(pairs) * i / 10) for i in range(1, 10)}

    def certify(row):
        report["pairs"].append(row)
        report["certified_pairs"] += 1
        report["remaining_pairs"] -= 1
        if row.get("swept_box_mm") is not None:
            report["culled"] += 1
        if "mate" in row:
            report["mates"].append(row["pair"])
        if progress and report["certified_pairs"] in milestones:
            progress(report)

    def bracket(shape, target, relative, r, fail, start_gap):
        # A witness deep inside a part is useful evidence but is not the entry pose.
        # Grow a certified prefix using an upper bound on point travel per unit
        # fraction. Never assume the distance is monotone or skip an earlier lobe.
        speed = r * abs(joint.end_si) if turn else abs(travel * relative)
        safe, gap, step = 0.0, start_gap, 0.002 / abs(travel)
        for _ in range(128):
            if (
                not speed
                or (fail - safe) * abs(travel) <= 0.005
                or report["query_count"] >= budget
                or time.monotonic() - start_time > 140
            ):
                break
            radius = max(0, gap - request.clearance_mm - EPS) / speed
            probe = min(fail, safe + max(radius, step))
            if probe >= fail:
                break
            report["query_count"] += 1
            distance = transform(shape, joint, probe * relative).distance(target)
            if not math.isfinite(distance) or distance < 0:
                break
            if distance < request.clearance_mm:
                fail, step = probe, step / 2
            elif (
                probe - safe <= radius
                or (distance - request.clearance_mm - EPS) >= (probe - safe) * speed
            ):
                safe, gap, step = probe, distance, 0.002 / abs(travel)
            else:
                step *= 2
        return [safe * travel, fail * travel]

    if progress:
        progress(report)
    for index, (key, other) in enumerate(pairs):
        pair = [key, other]
        if index < len(resume):
            if resume[index]["pair"] != pair:
                raise ValueError("Changed motion pair order")
            certify(resume[index])
            continue
        target = all_shapes[other]
        relative = speeds[key] - speeds[other]
        mobile = relative != 0
        r = radii.get(key, 0.0)
        a, b = bounds[key], bounds[other]
        low = separation(sweep_box(a, joint, relative, r), b)
        mate = mates.get(frozenset(pair))
        if low >= request.clearance_mm and not mate:
            certify(
                {
                    "pair": pair,
                    "swept_box_mm": low,
                    "intervals": [{"from": 0, "to": travel if mobile else 0, "gap_bound_mm": low}],
                }
            )
            continue
        proof = None
        if mate:
            if mate.normal == "linear_bearing":
                gap = linear_fit(objects[key], target, joint, relative, mate)
                if gap is not None:
                    certify(
                        {
                            "pair": pair,
                            "mate": mate.model_dump(),
                            "gap_mm": gap,
                            "proof": "Full engagement and positive separation of swept cylinder",
                        }
                    )
                    continue
            elif mate.normal == "coaxial":
                if coaxial(objects[key], joint):
                    proof = "Invariant moving surface of revolution"
            elif supported_contact(a, b, joint, mate):
                proof = "Invariant separating plane"
        if proof:
            gap = objects[key].distance(target)
            if (
                mate.min_gap_mm <= gap <= mate.max_gap_mm + EPS
                and volume(objects[key].intersect(target)) == 0
            ):
                certify(
                    {
                        "pair": pair,
                        "mate": mate.model_dump(),
                        "start_mm": gap,
                        "proof": proof + ", zero initial intersection volume",
                    }
                )
                continue
        intervals = []
        row = {"pair": pair, "intervals": intervals}
        stack = [(0.0, 1.0), (1.0, 1.0), (0.0, 0.0)] if mobile else [(0.0, 0.0)]
        while stack:
            start, end = stack.pop()
            mid = (start + end) / 2
            width = end - start
            if (
                report["query_count"] >= budget
                or (0 < width < 2**-22)
                or time.monotonic() - start_time > 140
            ):
                report.update(
                    status="unresolved",
                    witness={
                        "pair": pair,
                        "range": [start * travel, end * travel],
                        "reason": "query, subdivision or time budget",
                    },
                )
                return report
            report["query_count"] += 1
            shape = transform(objects[key], joint, mid * relative)
            measured = shape.distance(target)
            if not math.isfinite(measured) or measured < 0:
                raise ArithmeticError("invalid separation")
            if measured < request.clearance_mm or mate:
                report.update(
                    status="blocked",
                    witness={
                        "pair": pair,
                        "at": mid * travel,
                        "gap_mm": measured,
                        "overlap_mm3": volume(shape.intersect(target)),
                        "reason": "contact not established on invariant plane"
                        if mate
                        else "clearance",
                    },
                )
                if not mate:
                    report["witness"]["pair_first_gap_loss"] = (
                        bracket(objects[key], target, relative, r, mid, row["start_mm"])
                        if mid
                        else [0, 0]
                    )
                return report
            if not width:
                row["end_mm" if mid else "start_mm"] = measured
                continue
            displacement = (
                2 * r * math.sin(abs(joint.end_si) * width / 4)
                if turn
                else abs(travel * relative) * width / 2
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
        certify(row)
    return report


def check(root):
    request = Motion.model_validate_json((root / "motion-case.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    moving = request.resolve(plan)
    _, objects = reopen(root, plan)

    def progress(data):
        save(root, "sweep.tmp", data)
        (root / "sweep.tmp").replace(root / "sweep-progress.json")

    prior = root / "resume.json"
    report = check_pairs(
        objects,
        moving,
        request,
        secondary=request.secondary(plan),
        resume=json.loads(prior.read_bytes()) if prior.exists() else [],
        progress=progress,
    )
    progress(report)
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
    witness = report.get("witness") or {}
    if witness.get("overlap_mm3", 0) > 0 and all(k in objects for k in witness["pair"]):
        from .motion_section import section

        joint = request.joint
        total = joint.travel_deg if isinstance(joint, Hinge) else joint.travel_mm
        t = witness["at"] / total
        nested = request.secondary(plan)
        shapes = [
            transform(
                objects[k], joint, t * (1 + request.extra_travel_mm / total) if k in nested else t
            )
            if k in moving
            else objects[k]
            for k in witness["pair"]
        ]
        try:
            section(
                root,
                witness["pair"],
                shapes,
                witness["at"],
                report["unit"],
                witness["overlap_mm3"],
                joint.axis if report["unit"] == "mm" else None,
            )
        except (ValueError, ArithmeticError, RuntimeError):
            witness["section"] = "unavailable"
        if (root / "witness.svg").is_file():
            witness["section"] = "witness.svg"
    save(
        root,
        "motion.json",
        report
        | {
            "version": "travel.v1",
            "moving": moving,
            "dynamics": summary,
            "poses": poses,
            "scope": "Nominal rigid geometry. Cross-group and keepout pairs require clearance except proven named planar, coaxial or sliding contacts. Intra-group contact is allowed without penetration.",
        },
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]))

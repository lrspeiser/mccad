"""Screen roller envelopes and a prescribed hollow piece path through actual CAD triangles."""

import itertools
import math

import numpy as np

from .intake_sweep import apply, center, matcher, paired, polydata, rotation


def rollers(cad, angle):
    cfg = cad.cfg
    h = cfg.hinge
    m = rotation(angle, cad.axis)

    def at(key):
        x, z = center(cad.parts["transfer-" + key])
        return (m @ np.array([x, 0, z, 1]))[[0, 2]]

    bottom, top = at(h.lower), at(h.upper)
    span = float(np.linalg.norm(top - bottom))
    if span < 0.01:
        raise ValueError("Overlapping roller axes")
    core = span - h.lower_core_radius_mm - h.upper_core_radius_mm
    gap = span - h.lower_radius_mm - h.upper_radius_mm
    mid = bottom + (top - bottom) * (h.lower_core_radius_mm + core / 2) / span
    floor = min(float(apply(v, m)[:, 2].min()) for v in cad.hulls.values())
    overlap = cfg.od_mm - (top[1] - h.upper_radius_mm)
    return {
        "angle_deg": float(angle),
        "lower": bottom.tolist(),
        "upper": top.tolist(),
        "nip": mid.tolist(),
        "floor_mm": floor,
        "upper_engagement_mm": float(overlap),
        "lower_gap_mm": float(bottom[1] - h.lower_radius_mm),
        "core_gap_mm": core,
        "required_flex_mm": max(0, cfg.od_mm - gap),
        "touch_window": bool(
            floor >= cfg.min_floor_mm
            and overlap >= cfg.edge_margin_mm
            and bottom[1] - h.lower_radius_mm < cfg.od_mm
        ),
    }


def path(cad, r):
    c = cad.cfg
    x, z = r["lower"]
    start = [max(r["upper"][0], x) + c.length_mm * 0.6 + c.od_mm, c.od_mm / 2]
    mid = np.asarray(r["nip"])
    radius = c.hinge.lower_radius_mm + c.od_mm / 2 + 0.5
    angle = math.asin(np.clip((start[1] - z) / radius, -1, 1))
    finish = math.atan2(mid[1] - z, mid[0] - x)
    lead = [
        [x + radius * math.cos(a), z + radius * math.sin(a)] for a in np.linspace(angle, finish, 14)
    ]
    guide = np.asarray(c.hinge.exit_xz_mm) + [cad.row["shift_mm"], cad.row["lift_mm"]]
    points = [start, *lead, mid, guide, c.receiver_xz_mm]
    trace = []
    for a, b in itertools.pairwise(points):
        trace.extend(
            np.linspace(a, b, max(1, math.ceil(math.dist(a, b) / 10)), endpoint=False).tolist()
        )
    trace.append(c.receiver_xz_mm)
    return trace, math.dist(guide, c.receiver_xz_mm)


def handoff(cad, trace, across):
    import cadquery as cq

    cfg = cad.cfg
    axis = (0, 1, 0) if across else (1, 0, 0)
    origin = tuple(-a * cfg.length_mm / 2 for a in axis)
    pipe = cq.Solid.makeCylinder(cfg.od_mm / 2, cfg.length_mm, origin, axis)
    if cfg.id_mm:
        pipe = pipe.cut(cq.Solid.makeCylinder(cfg.id_mm / 2, cfg.length_mm, origin, axis))
    points, faces = pipe.tessellate(0.1, 0.12)
    shape = polydata(np.array([v.toTuple() for v in points]), np.array(faces))
    radii = (
        np.array(
            [cfg.od_mm, cfg.length_mm, cfg.od_mm]
            if across
            else [cfg.length_mm, cfg.od_mm, cfg.od_mm]
        )
        / 2
    )
    pos = np.array([[x, 0, z] for x, z in trace])
    boxes = np.c_[pos - radii, pos + radii]
    keys = cad.frame + cad.fixed + list(cad.extra) + cad.arm
    fixed = np.array([cad.parts[k]["bounds"] for k in keys[: -len(cad.arm)]])
    rhs = np.vstack([fixed, cad.positions[-1]])
    candidates = {}
    for j, k in paired(boxes, rhs):
        candidates.setdefault(keys[k], []).append(j)
    if sum(map(len, candidates.values())) > 60000:
        raise ValueError("Excessive passage sample count")
    results = []
    for key, frames in candidates.items():
        surface = cad.surface(key)
        if surface is None:
            continue
        # Express the tube in the frame of the imported part, keeping its OBB tree reusable.
        inv = np.linalg.inv(cad.transforms[-1]) if key in cad.arm else np.eye(4)
        contact = matcher(shape, surface)
        hits = []
        for j in frames:
            m = np.eye(4)
            m[:3, 3] = pos[j]
            if contact(inv @ m):
                hits.append(j)
        if hits:
            results.append(
                {
                    "key": key,
                    "name": cad.parts[key]["names"][-1],
                    "kind": "flex" if key in cad.compliant else "unclassified or rigid",
                    "frames": hits,
                }
            )
    return {
        "orientation": "across" if across else "end-first",
        "contacts": sorted(results, key=lambda r: r["frames"][0]),
        "clear_samples": not results,
    }


def diagnose(cad):
    h = cad.cfg.hinge
    r = rollers(cad, h.deploy_deg)
    trials = [rollers(cad, h.deploy_deg + d) for d in sorted(set(h.angle_offsets + [0]))]
    trace, gap = path(cad, r)
    passes = [handoff(cad, trace, o) for o in (True, False)]
    return {
        "rocker": relief(cad),
        "rollers": r,
        "sensitivity": trials,
        "path_xz_mm": trace,
        "transfer_span_mm": gap,
        "trials": passes,
        "scope": "Prescribed centerline, lateral or horizontal longitudinal pipe. Rigid surface contacts at sampled poses. Includes intended roller contact. Not a model of capture force, slip or compliance.",
    }


def relief(cad):
    """Hold the main joint deployed. Test the upper assembly against its own arm and the rest of the robot."""
    h = cad.cfg.hinge
    if not h.rocker:
        return None
    from .intake_sweep import bounds

    arm = cad.transforms[-1]
    end = np.array(cad.positions[-1])
    keys = sorted(cad.rocker)
    targets = [k for k in cad.arm if k not in cad.rocker] + cad.frame + cad.fixed + list(cad.extra)
    boxes = np.array(
        [end[cad.arm.index(k)] if k in cad.arm else cad.parts[k]["bounds"] for k in targets]
    )
    poses = []
    checks = {}
    states = []
    for deg in sorted(set(h.rocker.angles_deg + [0.0])):
        main = rollers(cad, h.deploy_deg)
        m = arm @ rotation(deg, cad.pin)
        poses.append(m)
        x, z = center(cad.parts["transfer-" + h.upper])
        top = (m @ [x, 0, z, 1])[[0, 2]]
        space = np.linalg.norm(top - main["lower"]) - h.upper_radius_mm - h.lower_radius_mm
        states.append(
            {
                "angle_deg": deg,
                "upper": top.tolist(),
                "required_flex_mm": max(0.0, float(cad.cfg.od_mm - space)),
                "reach_mm": float(cad.cfg.od_mm + h.upper_radius_mm - top[1]),
                "matrix": m.tolist(),
                "contacts": [],
            }
        )
        lhs = np.array([bounds(apply(cad.hulls[k], m)) for k in keys])
        for i, j in paired(lhs, boxes):
            checks.setdefault((keys[i], targets[j]), []).append(len(states) - 1)
    if sum(map(len, checks.values())) > 50000:
        raise ValueError("Limit secondary motion sweep")
    hits = []
    for (a, b), samples in checks.items():
        v = cad.surface(a)
        w = cad.surface(b)
        if v is None or w is None:
            continue
        inv = np.linalg.inv(arm) if b in cad.arm else np.eye(4)
        contact = matcher(v, w)
        found = [j for j in samples if contact(inv @ poses[j])]
        if not found:
            continue
        for j in found:
            states[j]["contacts"].append(len(hits))
        hits.append(
            {"a": a, "b": b, "names": [cad.parts[k]["names"][-1] for k in (a, b)], "samples": found}
        )
    for e in [e for e in hits if 0 not in e["samples"]][:8]:
        j = e["samples"][0]
        inv = np.linalg.inv(arm) if e["b"] in cad.arm else np.eye(4)
        e.update(witness_sample=j, intersection_mm3=cad.overlap(e["a"], e["b"], inv @ poses[j]))
    return {
        "axis_xz_mm": cad.pin.tolist(),
        "moving": keys,
        "samples": states,
        "pairs": hits,
        "scope": "Post-capture opening only. Belt moves with plate. Check persistent joint contacts separately. No measured spring or friction data.",
    }

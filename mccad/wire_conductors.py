"""Turn declared nets or provisional interfaces into separate wire solids."""

import math
from itertools import pairwise

import cadquery as cq
import numpy as np

from .harness_geometry import make_route
from .wire_search import Grid, norm
from .wire_spec import Circuit, Terminal


def draft(report, scene):
    """A and B are geometry indices only. No channel, electrical sign or H/L inferred."""
    devices = {d["id"]: d for d in report["devices"]}
    pins = {}
    lines = []
    for i, row in enumerate(report["routes"]):
        kind = row["kind"]
        pairs = []
        for side, key in enumerate(("source", "target")):
            d = devices[row[key]]
            if d["model"] == "PDP2" and row.get("estimates_mm"):
                b = np.reshape(d["bounds"], (2, 3))
                u, _v, w = np.argsort(b[1] - b[0])[::-1]
                p = np.array(row["estimates_mm"][side])
                axis = np.zeros(3)
                axis[w] = 1 if p[w] > b[:, w].mean() else -1
                p[w] = b[int(axis[w] > 0), w]
                pts = [(p + np.eye(3)[u] * s).tolist() for s in (-3.2, 3.2)]
                origin = "Estimated panel edge pair, not a numbered channel"
                owner = max(
                    d["members"],
                    key=lambda k: np.prod(
                        np.diff(np.reshape(scene.rows[k]["bounds"], (2, 3)), axis=0)
                    ),
                )
                label = f"feed{i + 1}"
            else:
                axis = d.get("cap_axis")
                pts = d.get("terminal_candidates_mm", {}).get(kind, [])
                origin = "Candidate paired bores. Polarity unknown"
                owner = d["members"][0]
                label = d["id"] + "." + kind
            names = []
            for j, p in enumerate(pts):
                name = label + "." + ("A" if j == 0 else "B")
                names.append(name)
                pins[name] = Terminal(
                    name=name,
                    point_mm=p,
                    exit_axis=list(axis) if axis is not None else None,
                    occurrence=owner,
                    evidence=origin,
                )
            pairs.append(names)
        if any(len(v) != 2 for v in pairs):
            report["unresolved"].append("Missing terminal pair on " + row["name"])
            continue
        for index, (p, q) in enumerate(zip(*pairs)):
            name = row["name"] + ("_A" if index == 0 else "_B")
            net = Circuit(
                name=name
                if kind == "power"
                else devices[row["source"]].get("network", "bus") + "_" + name[-1],
                pins=[p, q],
                od_mm=row["od_mm"] * 0.40,
                evidence="Provisional topology and diameter",
            )
            lines.append((net, p, q, row, index))
    return pins, lines


def unit(a):
    return a / max(norm(a), 1e-12)


def offset(points, amount):
    # Parallel transport a transverse vector. Avoid exchanging the two lanes at a turn.
    result = []
    axis = unit(points[-1] - points[0])
    side = np.eye(3)[np.argmin(abs(axis))]
    for i, p in enumerate(points):
        forward = unit(points[min(len(points) - 1, i + 1)] - points[max(0, i - 1)])
        side = unit(side - (side @ forward) * forward)
        result.append(p + side * amount)
    return result


def sweep(path, radius, od):
    points = [cq.Vector(*p) for p in path]
    line, solid, bends = make_route(
        points,
        (points[1] - points[0]).normalized(),
        (points[-1] - points[-2]).normalized(),
        radius,
        od,
    )
    count = max(8, math.ceil(line.Length() / 1.2) + 1)
    if count > 9000:
        raise ValueError("Conductor exceeds the sample limit")
    samples = np.array([p.toTuple() for p in line.sample(count)[0]])
    if norm(samples[-1] - path[0]) < norm(samples[0] - path[0]):
        samples = samples[::-1].copy()
    if max(norm(samples[0] - path[0]), norm(samples[-1] - path[-1])) > 0.01:
        raise ValueError("Unexpected swept endpoint")
    spans = [
        (np.array(e.startPoint().toTuple()), np.array(e.endPoint().toTuple()))
        for e in line.Edges()
        if e.geomType() == "LINE"
    ]
    return (
        solid,
        samples,
        spans,
        {
            "length_mm": round(line.Length(), 3),
            "bends": len(bends),
            "bend_mm": radius if bends else None,
            "waypoints_mm": np.array(path).round(5).tolist(),
        },
    )


def ranked(paths, net, target, scene_grid, previous):
    """Score feasible breakouts before doing expensive solid sweeps."""
    picks = []
    for path in paths:
        xyz = np.stack(path)
        seg = np.diff(xyz, axis=0)
        lengths = norm(seg)
        if lengths.min() < 0.01:
            continue
        unit_seg = seg / lengths[:, None]
        cosine = (unit_seg[:-1] * unit_seg[1:]).sum(axis=1).clip(-1, 1)
        tangent = np.r_[0, np.tan(np.arccos(cosine) * 0.5), 0]
        radii = (lengths - 0.02) / np.maximum(tangent[:-1] + tangent[1:], 1e-8)
        rad = min(target, float(radii.min()))
        if rad < net.od_mm * 0.62:
            continue
        points = np.concatenate(
            [
                np.linspace(a, b, max(2, math.ceil(v / 1.5)))
                for a, b, v in zip(xyz[:-1], xyz[1:], lengths)
            ]
        )
        cost = 0.0
        if scene_grid is not None:
            # Preserve the searched corridors. Avoid crossing solid stock at the breakout.
            dist = scene_grid.distance[tuple(scene_grid.idx(points).T)]
            cost += np.maximum(net.od_mm / 2 + 1.0 - dist[4:-4], 0).sum() * 3
        if previous:
            tree, radii = previous
            distance, ii = tree.query(points)
            penetration = radii[ii] + net.od_mm / 2 - distance
            cost += np.maximum(0, penetration[3:-3] + 0.2).sum() * 5
        cost += max(0, target - rad) * 1.2 + lengths.sum() * 0.01
        picks.append((cost, path, rad))
    for _, path, rad in sorted(picks, key=lambda x: x[0]):
        for radius in (rad, rad * 0.75):
            if radius >= net.od_mm * 0.62:
                yield path, round(radius, 4)


def earlier_wires(samples, rows):
    if not samples:
        return None
    from scipy.spatial import cKDTree

    tree = cKDTree(np.concatenate(list(samples.values())))
    radii = np.concatenate(
        [np.full(len(samples[w["name"]]), w["od_mm"] / 2) for w in rows if w["name"] in samples]
    )
    return tree, radii


def geometry(p, q, net, row, lane, request, grid, previous):
    a, b = np.array(p.point_mm), np.array(q.point_mm)
    delta = unit(b - a)
    if norm(a - b) < 0.1:
        raise ValueError("Pin locations coincide")
    start = unit(np.array(p.exit_axis)) if p.exit_axis else delta
    end = unit(np.array(q.exit_axis)) if q.exit_axis else -delta
    straight = start @ delta > 0.999999 and end @ delta < -0.999999
    paths = []
    if row is None:
        # Equal, transverse terminal exits can carry a U-shaped service loop.
        # Two tangent quarter turns replace four straight radius lengths.
        radius = request.bend_mm
        if net.extra_mm and start @ end > 0.999999 and abs(start @ delta) < 1e-6:
            reach = (net.extra_mm + (4 - math.pi) * radius) / 2
            if reach > radius and norm(b - a) > 2 * radius:
                model = sweep([a, a + start * reach, b + end * reach, b], radius, net.od_mm)
                model[3].update(loop_mm=net.extra_mm, extra_mm=0.0)
                return model
        if straight:
            pts = a + np.linspace(0, 1, int(norm(b - a)) + 2)[:, None] * (b - a)
            ix = tuple(grid.idx(pts).T)
            # Only terminal approaches may contact their host.
            body = grid.distance[ix][8:-8]
            if (
                not len(body) or body.min() >= request.clearance_mm + net.od_mm / 2
            ) and grid.reserved[ix].min() >= net.od_mm / 2 + request.clearance_mm:
                return sweep([a, b], request.bend_mm, net.od_mm)
        from .wire_layout import route

        result, _, _, _ = route(grid, a + start * 14, b + end * 14, net.od_mm, request)
        if "blocked" in result:
            raise ValueError(result["blocked"])
        middle = list(np.asarray(result["waypoints_mm"]))
    else:
        if "blocked" in row:
            raise ValueError(row["blocked"])
        middle = offset(np.asarray(row["waypoints_mm"]), net.od_mm * (0.58 if lane else -0.58))
    alternatives = [middle]
    if row is not None:
        alternatives.append(
            offset(np.asarray(row["waypoints_mm"]), net.od_mm * (-0.58 if lane else 0.58))
        )
    for middle in alternatives:
        for reach in [14, 8, 22, 30]:
            # See if alternative fan-out angles reduce collisions at shared contacts.
            # Preserve specified exit axes for all declared connectors.
            dirs = [(start, end)]
            if row is not None and row["kind"] == "CAN":
                dirs.extend(
                    (unit(start + side * 0.6 * delta), unit(end - side * 0.6 * delta))
                    for side in (1, -1)
                )
            for u, v in dirs:
                x, y = a + u * reach, b + v * reach
                mid = [pt for pt in middle if norm(pt - x) > 3 and norm(pt - y) > 3]
                paths.append([a, x, *mid, y, b])
                if len(mid) > 2:
                    paths.append([a, x, *mid[1:-1], y, b])
    last_failure = "No feasible bend at the selected wire size"
    for path, radius in ranked(paths, net, request.bend_mm, grid, previous):
        try:
            return sweep(path, radius, net.od_mm)
        except (RuntimeError, ArithmeticError, ValueError) as exc:
            last_failure = str(exc)[:90]
    raise ValueError("No valid sweep through both terminal exits. " + last_failure)


def complete(scene, report, request, grid=None):
    from .wire_diagram import diagram
    from .wire_motion import analyze
    from .wire_publish import publish, screen

    explicit = bool(request.pins)
    if explicit:
        pins = {p.name: p for p in request.pins}
        lines = [(net, a, b, None, 0) for net in request.nets for a, b in pairwise(net.pins)]
        used = {n for net in request.nets for n in net.pins}
        for name, term in pins.items():
            if term.occurrence not in scene.rows:
                raise ValueError("Unknown pin occurrence " + term.occurrence)
            box = np.array(scene.rows[term.occurrence]["bounds"]).reshape(2, 3)
            if np.any(abs(np.clip(term.point_mm, *box) - term.point_mm) > 0.25):
                raise ValueError("Terminal lies outside its occurrence " + name)
            if name not in used:
                report["unresolved"].append("Unconnected terminal " + name)
        grid = Grid(scene.tree, scene.libraries)
    else:
        pins, lines = draft(report, scene)
    report["terminals"] = {k: p.model_dump() for k, p in pins.items()}
    report["bundle_routes"] = report.pop("routes", [])
    report["bundle_fit"] = report.pop("fit", None)
    report["routes"] = []
    scene.added = {k: v for k, v in scene.added.items() if k.startswith("pad_")}
    scene.spans = {}
    samples = {}
    for i, (net, s, t, row, lane) in enumerate(lines, 1):
        name = f"wire_{i:03d}"
        p, q = pins[s], pins[t]
        record = {
            "name": name,
            "kind": "signal" if row is None else row["kind"],
            "source": p.occurrence,
            "target": q.occurrence,
            "start_pin": s,
            "end_pin": t,
            "net": net.name,
            "net_evidence": net.evidence,
            "od_mm": net.od_mm,
            "mapping": "declared" if net.confirmed and p.confirmed and q.confirmed else "inferred",
            "extra_mm": net.extra_mm,
            "bundle": row["name"] if row else None,
        }
        report["routes"].append(record)
        try:
            solid, pts, spans, details = geometry(
                p, q, net, row, lane, request, grid, earlier_wires(samples, report["routes"])
            )
        except (ValueError, RuntimeError, ArithmeticError) as exc:
            record["blocked"] = str(exc)[:150]
            continue
        scene.added[name] = solid
        scene.spans[name] = spans
        samples[name] = pts
        if explicit:
            grid.reserve(pts, net.od_mm / 2)
        record.update(details)
        if record["extra_mm"]:
            record.setdefault("review", []).append(
                "Extra length counted for reach only. No service loop geometry."
            )
    if len(samples) <= 16 and len(scene.rows) <= 100:
        screen(scene, report, samples)
    else:
        report["fit"] = {}
    if explicit and request.supports:
        from .wire_supports import supports

        supports(scene, report)
    for wire in report["routes"]:
        if (wire.get("bend_mm") or request.bend_mm) < request.bend_mm - 0.001:
            wire.setdefault("review", []).append("Bend below requested radius")
    report["motion"] = analyze(scene, report, samples, request)
    diagram(report)
    if request.action == "harness" and scene.added:
        return publish(scene, report, request)
    return report

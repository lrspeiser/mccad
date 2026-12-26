"""Build review-only wiring derivatives without changing the incoming product tree."""

import math

import cadquery as cq
import numpy as np

from .assembly_edit import installed, revision, shape_library
from .electrical import overview, survey
from .exchange import placement
from .harness_geometry import make_route
from .wire_search import Grid, norm


class Scene:
    def __init__(self, tree):
        self.tree = tree
        self.rows = {r["id"]: r for r in tree["instances"]}
        self.libraries, self.shapes, self.resolve = shape_library(tree["definitions"])
        self.cache = {}
        self.boxes = np.array([r["bounds"] for r in self.rows.values()])
        self.ids = list(self.rows)
        self.added = {}
        self.spans = {}

    def body(self, key):
        if key not in self.cache:
            row = self.rows[key]
            self.cache[key] = self.resolve(row["ref"]).moved(placement(row["matrix"]))
        return self.cache[key]

    def nearby(self, lo, hi):
        return [
            self.ids[i]
            for i in np.flatnonzero(((self.boxes[:, :3] <= hi) & (self.boxes[:, 3:] >= lo)).all(1))
        ]

    def motor(self, d):
        body = self.body(d["members"][0])
        cylinders = [f for f in body.Faces() if f.geomType() == "CYLINDER"]
        if not cylinders:
            return center(d)
        axis = max(cylinders, key=lambda f: f.Area())._geomAdaptor().Cylinder().Axis()
        u = np.array(axis.Direction().Coord())
        root = np.array(axis.Location().Coord())
        points = np.array([p.toTuple() for p in body.Vertices()]) - root
        t = points @ u
        r = norm(points - t[:, None] * u)
        # Pair thin concentric annuli and bores on the same end cap. These
        # dimensions distinguish geometry candidates, never electrical polarity.
        from .mechanism_geometry import body_features

        bands, _ = body_features(body)
        terminals = {"power": [], "CAN": []}
        for feature in bands:
            if not feature["external"] or feature["length_mm"] > 0.4:
                continue
            dia = feature["diameter_mm"]
            p = np.asarray(feature["center"])
            if abs(np.dot(feature["axis"], u)) < 0.995:
                continue
            kind = "power" if 6.6 < dia < 7.6 else "CAN" if 5.0 < dia < 6.1 else None
            if not kind:
                continue
            for hole in bands:
                if hole["external"] or abs(np.dot(hole["axis"], u)) < 0.995:
                    continue
                offset = np.asarray(hole["center"]) - p
                if norm(offset - u * (offset @ u)) > 0.05 or norm(offset) > 6:
                    continue
                if abs(hole["diameter_mm"] - ({"power": 3.65, "CAN": 2.26}[kind])) < 0.25:
                    terminals[kind].append(p.tolist())
                    break
        if all(len(v) == 2 for v in terminals.values()):
            d["terminal_candidates_mm"] = terminals
            d["approach_basis"] = "paired annuli and bores · polarity unknown"
            mid = np.mean(terminals["power"], axis=0)
            d["cap_axis"] = (u if (mid - root) @ u > (t.max() + t.min()) * 0.5 else -u).tolist()
            radial = mid - root - u * ((mid - root) @ u)
            if norm(radial) > 0.01:
                return mid + radial / norm(radial) * (r.max() - norm(radial) + 12)
        d["approach_basis"] = "endcap estimate only"
        # Thin projecting shaft on one end. Search outside the other endcap.
        barrel = t[r > r.max() * 0.60]
        upper = t.max() - barrel.max()
        lower = barrel.min() - t.min()
        return root + u * (t.max() + 9 if upper < lower else t.min() - 9)


def center(device):
    return np.mean(np.array(device["bounds"]).reshape(2, 3), axis=0)


def outlets(panel, scene):
    # The switch rows give lateral spacing only, never physical channel numbering.
    lo, hi = np.array(panel["bounds"]).reshape(2, 3)
    u, v, w = np.argsort(hi - lo)[::-1]
    rows = [scene.rows[k] for k in panel["members"]]
    switches = [
        center(r) for r in rows if r["bounds"][u + 3] - r["bounds"][u] < (hi[u] - lo[u]) * 0.3
    ]
    sign = 1 if not switches or np.mean(switches, 0)[w] >= center(panel)[w] else -1
    ports = []
    for s in (1, -1):
        for t in np.linspace(0.07, 0.93, 12):
            p = center(panel)
            p[u] = lo[u] + (hi[u] - lo[u]) * t
            p[v] += s * (hi[v] - lo[v]) * 0.44
            p[w] += sign * ((hi[w] - lo[w]) / 2 + 10)
            ports.append(p)
    return np.array(ports)


def networks(panel, motors, scene, request):
    from scipy.optimize import linear_sum_assignment

    ports = outlets(panel, scene)
    ends = np.stack([scene.motor(d) for d in motors])
    costs = norm(ports[:, None, :] - ends[None, :, :])
    ri, ci = linear_sum_assignment(costs)
    for i, j in sorted(zip(ri, ci), key=lambda pair: costs[pair]):
        yield "power", panel, motors[j], ports[i], ends[j]
    for j in sorted(set(range(len(ends))) - set(ci)):
        yield "power", panel, motors[j], None, ends[j]
    if request.include_can:
        # Geometric cable allowance only. Never infer a controller, bus or termination.
        for i, d in enumerate(motors):
            if "terminal_candidates_mm" in d:
                candidates = d["terminal_candidates_mm"]
                ends[i] += np.mean(candidates["CAN"], 0) - np.mean(candidates["power"], 0)
        for bus in dict.fromkeys(d.get("network", "bus") for d in motors):
            remaining = [i for i, d in enumerate(motors) if d.get("network", "bus") == bus]
            here = center(panel)
            prev = None
            while remaining:
                j = min(remaining, key=lambda i: norm(ends[i] - here))
                remaining.remove(j)
                if prev is not None:
                    yield "CAN", motors[prev], motors[j], here, ends[j]
                here = ends[j]
                prev = j


def route(grid, a, b, diameter, request):
    reason = "No free approach near device"
    # Prefer room for smooth bends. A denser area can require a smaller search halo.
    from scipy.ndimage import label

    for attempt, extra in enumerate((3.0, 0.0, 6.0, 1.0, 4.0, 0.0, 2.0, 0.0, 1.0)):
        free = grid.free(diameter / 2, request.clearance_mm + extra)
        labels, _ = label(free)
        free = labels == np.bincount(labels.ravel())[1:].argmax() + 1 if labels.max() else free
        bias = (
            (b - a)
            / (norm(b - a) + 1.0e-9)
            * [0.0, 0.0, 0.0, 14.0, -8.0, 20.0, 9.0, -18.0, -12.0][attempt]
        )
        start, end = grid.nearest(a + bias, free), grid.nearest(b - bias, free)
        if start is not None and norm(grid.xyz(start) - a) > 40:
            start = None
        if end is not None and norm(grid.xyz(end) - b) > 40:
            end = None
        if start is None or end is None:
            continue
        path = grid.search(start, end, free)
        if path is None or len(path) < 2:
            reason = "No free grid path"
            continue
        los = grid.free(diameter / 2, request.clearance_mm)
        xyz = grid.pull(path, los) if attempt % 2 == 0 else grid.pull(path[::-1], los)[::-1]
        # Straighten short doglegs where a full-radius tangent fillet won't fit.
        while len(xyz) > 2:
            directions = np.diff(xyz, axis=0)
            lengths = norm(directions)
            unit = directions / lengths[:, None]
            angles = np.arccos(np.clip((unit[1:] * unit[:-1]).sum(1), -1.0, 1.0))
            trim = np.r_[0.0, request.bend_mm * np.tan(angles * 0.5), 0.0]
            short = trim[:-1] + trim[1:] - lengths
            if short.max() < -0.01:
                break
            j = int(short.argmax())
            choices = [k for k in (j, j + 1) if 0 < k < len(xyz) - 1]
            xyz = np.delete(xyz, min(choices, key=lambda k: trim[k]), 0)
        points = [cq.Vector(*p) for p in xyz]
        try:
            line, solid, bends = make_route(
                points,
                (points[1] - points[0]).normalized(),
                (points[-1] - points[-2]).normalized(),
                request.bend_mm,
                diameter,
            )
        except (ValueError, RuntimeError, ArithmeticError) as e:
            reason = str(e)[:100]
            continue
        samples = np.array(
            [p.toTuple() for p in line.sample(max(6, math.ceil(line.Length() / 2) + 1))[0]]
        )
        ix = tuple(grid.idx(samples).T)
        if (
            min(grid.reserved[ix].min(), grid.distance[ix].min())
            < diameter / 2 + request.clearance_mm
        ):
            reason = "Bend encroaches on reserved space"
            continue
        return (
            {
                "length_mm": round(line.Length(), 2),
                "waypoints_mm": xyz.tolist(),
                "bends": len(bends),
                "approach_offsets_mm": [
                    round(float(norm(xyz[0] - a)), 2),
                    round(float(norm(xyz[-1] - b)), 2),
                ],
            },
            solid,
            samples,
            [
                (np.array(e.startPoint().toTuple()), np.array(e.endPoint().toTuple()))
                for e in line.Edges()
                if e.geomType() == "LINE"
            ],
        )
    return {"blocked": reason}, None, None, []


def resolve_step_pins(pins, instances):
    """A STEP viewer selects a component. A wiring endpoint needs one specific body."""
    bodies = {}
    for row in instances:
        component, sep, index = row["id"].partition(":")
        if sep and index.isdecimal():
            bodies.setdefault(component, []).append(row["id"])
    result = []
    for pin in pins:
        choices = bodies.get(pin.occurrence, [])
        if len(choices) > 1:
            raise ValueError(
                f"Pin {pin.name} on {pin.occurrence} needs a specific body ID "
                f"({len(choices)} bodies, including {choices[0]} and {choices[1]})."
            )
        # Keep explicit IDs and unknown IDs for the usual occurrence and bounds checks.
        result.append(pin.model_copy(update={"occurrence": choices[0]}) if choices else pin)
    return result


def plan(request):
    if request.example:
        from .wire_example import lamp

        request = lamp(request)
    conductors = request.action in ("harness", "schematic")
    tree = installed(request.source) if request.source else revision(request.base)[1]
    report = survey(tree, request.refresh_catalog)
    if conductors:
        from .wire_conductors import complete

        if request.pins:
            if len(tree["instances"]) > 10000:
                raise ValueError("Select a smaller assembly")
            if request.source:
                request = request.model_copy(
                    update={"pins": resolve_step_pins(request.pins, tree["instances"])}
                )

        report.update(
            source=tree["source"],
            mounts=[],
            routes=[],
            settings=request.model_dump(exclude={"source", "base"}),
        )
        if request.pins:
            report["unresolved"] = [
                "Confirm completeness of the supplied device and net schedule, loads, protection and installation."
            ]
            return complete(Scene(tree), report, request)
    panels = [d for d in report["devices"] if d["model"] == "PDP2"]
    motors = [d for d in report["devices"] if d["model"].startswith("X")]
    if len(panels) != 1 or not motors:
        if conductors:
            report["unresolved"].insert(
                0,
                "Supply named pins and ordered nets for this assembly. No supported automatic mapping was found.",
            )
            return overview({k: v for k, v in report.items() if k != "source"}, tree["source"])
        report["unresolved"].insert(
            0, "Routing requires recognized devices and a distribution panel."
        )
        return overview(report, tree["source"])
    if len(motors) > 64 or len(tree["instances"]) > 10000:
        raise ValueError("Select a smaller assembly for the routing search")
    if request.networks:
        for spec in request.networks:
            for group in spec.groups:
                matches = [m for m in motors if m["id"] == group or m["id"].startswith(group + ".")]
                if not matches:
                    raise ValueError("No motor matches network member " + group)
                for m in matches:
                    if "network" in m:
                        raise ValueError("Overlapping device network assignments")
                    m["network"] = spec.name
            count = sum(m.get("network") == spec.name for m in motors)
            if spec.expected_nodes and spec.expected_nodes != count:
                report["unresolved"].append(
                    f"{spec.name} has {count} motor candidates but {spec.expected_nodes} expected. Check the physical device map."
                )
        if any("network" not in d for d in motors):
            raise ValueError("Supply a bus group for every candidate motor")
    scene = Scene(tree)
    grid = Grid(tree, scene.libraries)
    report.update(
        routes=[],
        mounts=[],
        settings=request.model_dump(exclude={"source", "base"}),
        grid_mm=grid.pitch,
    )
    sampled = {}
    for n, (kind, start, end, a, b) in enumerate(networks(panels[0], motors, scene, request), 1):
        diameter = request.power_od_mm if kind == "power" else request.can_od_mm
        name = kind + "_" + str(n)
        row = {
            "name": name,
            "kind": kind,
            "source": start["id"],
            "target": end["id"],
            "od_mm": diameter,
        }
        report["routes"].append(row)
        if a is None:
            row["blocked"] = "No remaining provisional panel slot"
            continue
        result, solid, samples, spans = route(grid, a, b, diameter, request)
        row.update(result)
        if solid is not None:
            for role, device, point in (
                ("start", start, result["waypoints_mm"][0]),
                ("end", end, result["waypoints_mm"][-1]),
            ):
                if terminals := device.get("terminal_candidates_mm", {}).get(kind):
                    row[role + "_to_bores_mm"] = norm(np.array(terminals) - point).round(2).tolist()
        row.update(estimates_mm=[a.tolist(), b.tolist()])
        if solid is not None:
            grid.reserve(samples, diameter / 2)
            scene.added[name] = solid
            sampled[name] = samples
            scene.spans[name] = spans
    from .wire_publish import screen

    screen(scene, report, sampled)
    if request.supports:
        from .wire_supports import supports

        supports(scene, report)
    if conductors:
        return complete(scene, report, request, grid)
    from .wire_service import review

    review(scene, report, sampled)
    routed = sum("blocked" not in r for r in report["routes"])
    report["summary"] = (
        f"{routed} of {len(report['routes'])} paths · {len(report['mounts'])} supports · no confirmed pins"
    )
    report["source"] = tree["source"]
    report["unresolved"].append(
        "Generated envelopes end at estimated approaches. No wire reaches a confirmed pin. Check any segment below the chassis or outside its permitted envelope."
    )
    if request.action == "build" and scene.added:
        from .wire_publish import publish

        return publish(scene, report, request)
    return report

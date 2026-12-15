"""Bounded front-layer router. Source edits are transactional and DRC is independent."""

import heapq
import itertools
import math
import re
from pathlib import Path
from typing import Annotated

from pydantic import Field

from .delivery import BundleRef
from .eda import check_kicad, fit_build, signed_board, stage_board, workdir, write_model
from .kicad_board import connectivity, identity, model, numeric, parse
from .packages import publish_files, save
from .validation import Strict

Net = Annotated[str, Field(min_length=1, max_length=128)]


class Match(Strict):
    first: Net
    second: Net
    max_skew_mm: float = Field(ge=0, le=500)


class RouteBoard(BundleRef):
    nets: list[Net] = Field(
        min_length=1,
        max_length=12,
        description="Order matters. Each named net must have exactly two front pads and no existing segments.",
    )
    width_mm: float = Field(default=0.35, ge=0.05, le=5, multiple_of=0.001)
    clearance_mm: float = Field(default=0.3, ge=0.05, le=5)
    edge_mm: float = Field(default=0.5, ge=0.05, le=10)
    pitch_mm: float = Field(default=0.5, ge=0.1, le=2, multiple_of=0.001)
    match: list[Match] = Field(default_factory=list, max_length=6)


def point_gap(p, a, b):
    u, v = b[0] - a[0], b[1] - a[1]
    x, y = p[0] - a[0], p[1] - a[1]
    scale = u * u + v * v
    t = min(1, max(0, (x * u + y * v) / scale)) if scale else 0
    return math.hypot(x - u * t, y - v * t)


def segment_gap(a, b, c, d):
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
        return 0
    return min(point_gap(a, c, d), point_gap(b, c, d), point_gap(c, a, b), point_gap(d, a, b))


def route(start, end, limits, barriers, spec, budget):
    """A* on an eight-connected lattice with conservative swept-capsule checks."""
    pitch = spec.pitch_mm
    goal = tuple(round((q - p) / pitch) for p, q in zip(start, end, strict=True))

    def location(cell):
        return tuple(round(start[i] + pitch * cell[i], 6) for i in range(2))

    if math.dist(location(goal), end) > 1e-6 or not any(goal):
        raise ValueError("Use distinct pads with displacement divisible by pitch_mm")
    edge = spec.edge_mm + spec.width_mm / 2

    def inside(pt):
        return all(lo + edge <= v <= hi - edge for (lo, hi), v in zip(limits, pt, strict=True))

    if not inside(start) or not inside(end):
        raise ValueError("Endpoint outside the routing boundary")
    obstacles = []
    for c, d, rad in barriers:
        delta = rad + spec.clearance_mm + spec.width_mm / 2 + 1e-6
        obstacles.append(
            (
                min(c[0], d[0]) - delta,
                max(c[0], d[0]) + delta,
                min(c[1], d[1]) - delta,
                max(c[1], d[1]) + delta,
                c,
                d,
                delta,
            )
        )

    def valid(a, b):
        if not inside(b):
            return False
        xmin, xmax = sorted([a[0], b[0]])
        ymin, ymax = sorted([a[1], b[1]])
        for left, right, bottom, top, c, d, dist in obstacles:
            if xmax < left or xmin > right or ymax < bottom or ymin > top:
                continue
            if (point_gap(c, a, b) if c == d else segment_gap(a, b, c, d)) < dist:
                return False
        return True

    # Resolve equal-length paths toward long straight runs. Euclidean ties
    # otherwise favor staircases all along a shallow diagonal.
    def estimate(q):
        x, y = sorted([abs(goal[0] - q[0]), abs(goal[1] - q[1])])
        return y + x * (math.sqrt(2) - 1)

    queue = [(0, 0, (0, 0))]
    costs = {(0, 0): 0}
    prev = {}
    while queue:
        _, cost, p = heapq.heappop(queue)
        if cost > costs[p]:
            continue
        if p == goal:
            points = [location(p)]
            last = None
            while p in prev:
                q = prev[p]
                step = p[0] - q[0], p[1] - q[1]
                if step == last:
                    points.pop()
                points.append(location(q))
                last, p = step, q
            return [list(pt) for pt in reversed(points)]
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("Route search budget exhausted. Change pitch, placement or net order.")
        a = location(p)
        for u, v in [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)]:
            q = p[0] + u, p[1] + v
            value = cost + math.hypot(u, v)
            if p in prev and (p[0] - prev[p][0], p[1] - prev[p][1]) != (u, v):
                value += 0.2
            if value >= costs.get(q, math.inf) - 1e-9 or not valid(a, location(q)):
                continue
            prev[q] = p
            costs[q] = value
            heapq.heappush(queue, (value + estimate(q), value, q))
    raise ValueError("No route on this lattice. Change pitch, placement or net order.")


def solve(text, request):
    root = parse(text, "kicad_pcb")
    before = model(root)
    edges = before["outline"]
    if (
        len(edges) != 1
        or edges[0]["kind"] != "gr_rect"
        or any(root.all(k) for k in ("via", "zone", "arc", "group", "rule_area"))
    ):
        raise ValueError(
            "Routing requires one rectangular outline without vias, arcs, groups or zones"
        )
    if len(set(request.nets)) != len(request.nets):
        raise ValueError("Specify each net once")
    limits = [sorted(p) for p in zip(*edges[0]["points"], strict=True)]
    codes = {}
    for n in root.all("net"):
        if (
            len(n.args) != 2
            or not re.fullmatch("[0-9]{1,9}", n.args[0])
            or n.args[1] in codes
            or n.args[0] in codes.values()
        ):
            raise ValueError("Require unique numbered net declarations")
        codes[n.args[1]] = n.args[0]
    tracks = []
    for row in before["segments"]:
        if row["net"] in request.nets:
            raise ValueError("Selected net already contains tracks")
        if not 0 < row["width_mm"] <= 100:
            raise ValueError("Invalid existing trace width")
        if row["layer"] == "F.Cu":
            tracks.append((row["start"], row["end"], row["width_mm"] / 2))
    pads = []
    for fp in root.all("footprint"):
        ref = identity(fp)[0]
        if fp.all("zone") or any(
            node.value("layer") in {"F.Cu", "Edge.Cuts"}
            for node in fp.children
            if node.kind.startswith("fp_")
        ):
            raise ValueError("Unsupported footprint copper or edge shape")
        for item, pad in zip(fp.all("pad"), before["components"][ref]["pads"], strict=True):
            if (
                pad["shape"] not in {"rect", "circle", "oval", "roundrect"}
                or item.one("drill")
                and item.one("drill").one("offset")
            ):
                raise ValueError("Unsupported pad shape or offset")
            sizes = numeric(item.one("size").args, 2)
            if min(sizes) <= 0:
                raise ValueError("Invalid pad dimensions")
            if pad["net"] in request.nets and (
                "F.Cu" not in item.one("layers").args
                or pad["type"] != "smd"
                or min(sizes) < request.width_mm
            ):
                raise ValueError("Endpoints must be front SMD pads at least as wide as the trace")
            pads.append((pad["net"], ref + "." + pad["pin"], pad["at_mm"], math.hypot(*sizes) / 2))
    if len(pads) + len(tracks) > 512:
        raise ValueError("Select a smaller routing region")
    if any(item.value("layer") == "F.Cu" and item.kind.startswith("gr_") for item in root.children):
        raise ValueError("Graphic copper requires explicit keepouts")
    drills = [(d["at_mm"], d["at_mm"], max(d["size_mm"]) / 2) for d in before["drills"]]
    routes = {}
    lines = []
    budget = [min(40000, 2000000 // max(1, len(pads) + len(tracks)))]
    for name in request.nets:
        pins = [(ref, p) for net, ref, p, _ in pads if net == name]
        if len(pins) != 2 or name not in codes or codes[name] == "0":
            raise ValueError("Choose named nets with precisely two connected pads")
        barriers = tracks + drills + [(p, p, radius) for net, _, p, radius in pads if net != name]
        points = route(pins[0][1], pins[1][1], limits, barriers, request, budget)
        length = 0
        for a, b in itertools.pairwise(points):
            length += math.dist(a, b)
            tracks.append((a, b, request.width_mm / 2))
            lines.append(
                f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {request.width_mm}) (layer "F.Cu") (net {codes[name]}))'
            )
        routes[name] = {"pins": [ref for ref, _ in pins], "points_mm": points, "length_mm": length}
    matches = []
    for pair in request.match:
        if pair.first == pair.second or not {pair.first, pair.second} <= routes.keys():
            raise ValueError("Choose two different routed nets for a length comparison")
        skew = abs(routes[pair.first]["length_mm"] - routes[pair.second]["length_mm"])
        matches.append(
            pair.model_dump() | {"skew_mm": skew, "passed": skew <= pair.max_skew_mm + 1e-7}
        )
    updated = text[: root.end - 1] + "\n".join(lines) + "\n" + text[root.end - 1 :]
    after = model(parse(updated, "kicad_pcb"))
    if connectivity(before) != connectivity(after) or len(after["segments"]) != len(
        before["segments"]
    ) + len(lines):
        raise ValueError("Route did not round-trip")
    return updated, after, {"routes": routes, "length_checks": matches, "new_segments": len(lines)}


def eda_route(request: RouteBoard) -> dict[str, object]:
    """Connect requested two-pad front SMD nets with horizontal, vertical and 45 degree traces on a rectangular KiCad PCB. Save a separate signed review and run KiCad DRC if available."""
    source, manifest, digest = signed_board(request.handle)
    with workdir() as temp:
        root = Path(temp)
        stage_board(root, source, manifest)
        path = root / "board.kicad_pcb"
        updated, board, report = solve(path.read_text(), request)
        path.write_text(updated)
        design = write_model(root, board)
        fit_build(root, board)
        kicad = check_kicad(root, wanted=True)
        state = (
            "issues"
            if kicad["status"] == "issues"
            or not all(item["passed"] for item in report["length_checks"])
            else "unverified"
            if kicad["status"] != "checked"
            else "review"
        )
        report.update(
            status=state,
            kicad=kicad,
            inputs=request.model_dump(exclude={"handle"}),
            base_manifest_sha256=digest,
            scope="Sequential single-layer lattice routing. Length comparisons only. Impedance, differential coupling and physical qualification remain open.",
        )
        save(root, "routing.json", report)
        return publish_files(
            root,
            {
                "status": "eda_plan",
                "eda": design,
                "source": design["board_sha256"],
                "solids": 1,
                "routing": report,
            },
        )

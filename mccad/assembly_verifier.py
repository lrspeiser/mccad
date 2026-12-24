"""Reference-free static inspection. No drawings, answers or model opinions are inputs."""

import math
from collections import defaultdict
from itertools import combinations

import numpy as np


def _stations(shape):
    """Full cylindrical surfaces in world space, joining split STEP faces."""
    import cadquery as cq
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    groups = defaultdict(float)
    for face in shape.Faces():
        if face.geomType() != "CYLINDER":
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        cylinder = surface.Cylinder()
        axis = np.array(cylinder.Axis().Direction().Coord())
        if axis[np.argmax(abs(axis))] < 0:
            axis = -axis
        origin = np.array(cylinder.Location().Coord())
        center = origin - axis * (axis @ origin)
        lo, hi = sorted(
            float(axis @ surface.Value(surface.FirstUParameter(), v).Coord())
            for v in (surface.FirstVParameter(), surface.LastVParameter())
        )
        if cylinder.Radius() < 0.05 or hi - lo < 0.04:
            continue
        point = np.array(
            surface.Value(surface.FirstUParameter(), surface.FirstVParameter()).Coord()
        )
        radial = point - origin - axis * (axis @ (point - origin))
        inward = float(np.array(face.normalAt(cq.Vector(*point)).toTuple()) @ radial) < 0
        key = (
            *np.round([*axis, *center, cylinder.Radius(), lo, hi], 5),
            inward,
        )
        groups[key] += surface.LastUParameter() - surface.FirstUParameter()
    return [
        (np.array(key[:3]), np.array(key[3:6]), *key[6:])
        for key, span in groups.items()
        if span >= 1.95 * math.pi
    ]


def _polar(name, stations):
    """Find non-palindromic axial profiles. The correct direction needs an external datum."""
    groups = defaultdict(list)
    for axis, center, r, a, b, inner in stations:
        groups[(*axis, *center)].append((r, a, b, inner))
    candidates = []
    for line, profile in groups.items():
        if not any(x[3] for x in profile) or not any(not x[3] for x in profile):
            continue
        lo = min(x[1] for x in profile)
        hi = max(x[2] for x in profile)
        if hi - lo > max(x[0] for x in profile) * 6:
            continue
        mirrored = sorted((r, round(hi - b, 3), round(hi - a, 3), i) for r, a, b, i in profile)
        actual = sorted((r, round(a - lo, 3), round(b - lo, 3), i) for r, a, b, i in profile)
        if actual == mirrored:
            continue

        def end(high, profile=profile, lo=lo, hi=hi):
            return sorted(
                {
                    round(float(2 * r), 3)
                    for r, a, b, _ in profile
                    if abs(b - hi if high else a - lo) < 0.05
                }
            )

        candidates.append(
            (
                max(x[0] for x in profile),
                {
                    "part": name,
                    "axis": list(line[:3]),
                    "ends": [round(float(lo), 3), round(float(hi), 3)],
                    "diameters": [end(False), end(True)],
                },
            )
        )
    if candidates:
        return max(candidates, key=lambda x: x[0])[1]


def _interfaces(first, second, tol):
    """Look for nearby parallel journals and bores or matching patterns across a joint."""
    align = []
    seats = []
    for d, p, r, a, b, inner in first:
        for e, q, s, c, f, other in second:
            if (
                not (inner or other)
                or np.max(abs(d - e)) > 1e-5
                or abs(r - s) > max(0.5, 0.15 * max(r, s))
            ):
                continue
            shared = min(b, f) - max(a, c)
            if shared < -max(1, min(r, s)) or (inner and other and shared > tol):
                continue
            delta = q - p
            offset = float(np.linalg.norm(delta))
            if offset > min(3, 0.45 * min(r, s)):
                continue
            if offset > tol:
                if inner == other and abs(r - s) > 0.1:
                    continue
                align.append((tuple(np.round(delta, 4)), tuple(p.round(4)), round(offset, 4)))
            elif inner != other and shared > tol:
                clearance = r - s if inner else s - r
                seats.append((round(float(shared), 3), round(float(clearance), 4)))
    return align, seats


def _alternate_seats(stations, tol):
    """Report other locations that can satisfy two concentric diameters together.

    This is a hypothesis, not a constraint or permission to shift an occurrence.
    """

    targets = defaultdict(list)
    for name, lines in stations.items():
        for axis, point, r, lo, hi, inner in lines:
            targets[(tuple(axis), round(float(r), 3), inner)].append(
                (name, point + axis * ((hi + lo) / 2))
            )
    alternatives = []
    for name, lines in stations.items():
        offered = defaultdict(set)
        for axis, point, r, lo, hi, inner in lines:
            candidates = targets[(tuple(axis), round(float(r), 3), not inner)]
            if len(candidates) > 96:
                continue
            for other, midpoint in candidates:
                if name == other:
                    continue
                shift = midpoint - (point + axis * ((hi + lo) / 2))
                offered[tuple(np.round(shift, 3))].add((other, float(r), inner))
        for shift, mates in offered.items():
            if np.linalg.norm(shift) <= tol or len({x[1] for x in mates}) < 2:
                continue
            if len({x[2] for x in mates}) < 2:
                continue
            alternatives.append([name, list(shift), sorted({x[0] for x in mates})])
    return alternatives


def verify(bodies, *, tolerance_mm=0.05, max_pairs=480):
    """Screen occurrences without a reference. A warning never authorizes an edit."""
    from .solids import collisions, extents

    if not 1 <= len(bodies) <= 96 or sum(len(s.Faces()) for s in bodies.values()) > 16000:
        raise ValueError("Choose a subassembly with at most 96 occurrences and 16000 faces.")
    if not 0 < tolerance_mm <= 1 or max_pairs < 1:
        raise ValueError("Invalid inspection tolerance or pair limit")
    tol = tolerance_mm
    bounds = {n: np.array(extents(s)).reshape(2, 3) for n, s in bodies.items()}
    invalid = [n for n, s in bodies.items() if not s.isValid() or not s.Solids()]
    stations = {}
    unresolved = []
    polar = []
    for name, shape in bodies.items():
        try:
            lines = _stations(shape)
            item = _polar(name, lines)
            if item:
                polar.append(item)
            if len(lines) > 128:
                unresolved.append([name, "cylinder limit"])
            stations[name] = lines[:128]
        except (RuntimeError, ValueError, ArithmeticError, TypeError):
            unresolved.append([name, "profile"])
            stations[name] = []
    pairs = []
    for a, b in combinations(bodies, 2):
        lo = np.maximum(bounds[a][0], bounds[b][0])
        hi = np.minimum(bounds[a][1], bounds[b][1])
        lower = float(np.linalg.norm(np.maximum(0, lo - hi)))
        pairs.append((lower, a, b))
    pairs.sort()
    nearby = [x for x in pairs if x[0] <= max(2, tol * 3)]
    hits = []
    distances = []
    corrections = []
    seats = []
    links = defaultdict(set)
    for _, a, b in nearby[:max_pairs]:
        left, right = bodies[a], bodies[b]
        try:
            dist = float(left.distance(right))
            if not math.isfinite(dist):
                raise ValueError("Unresolved distance")
            distances.append([a, b, round(dist, 5)])
            if dist <= tol:
                links[a].add(b)
                links[b].add(a)
        except (RuntimeError, ValueError, ArithmeticError, TypeError):
            unresolved.append([a, b, "distance"])
        try:
            for hit in collisions({a: left, b: right}):
                hits.append([a, b, round(hit["volume_mm3"], 5)])
        except (RuntimeError, ValueError, ArithmeticError, TypeError):
            unresolved.append([a, b, "intersection"])
        align, seat = _interfaces(stations[a], stations[b], tol)
        if seat:
            seats.append([a, b, *max(seat)])
        votes = defaultdict(set)
        for delta, axis, _ in align:
            votes[delta].add(axis)
        for vector, axes in votes.items():
            corrections.append([a, b, list(vector), len(axes)])
    groups = []
    remaining = set(bodies)
    while remaining:
        stack = [min(remaining)]
        group = set()
        while stack:
            node = stack.pop()
            if node not in group:
                group.add(node)
                stack.extend(links[node] - group)
        remaining -= group
        groups.append(sorted(group))
    groups.sort(key=len, reverse=True)
    corrections.sort(key=lambda row: (-row[3], np.linalg.norm(row[2])))
    hits.sort(key=lambda row: -row[2])
    gaps = sorted([r for r in distances if tol < r[2] <= 2], key=lambda row: row[2])
    limited = len(nearby) > max_pairs
    status = (
        "incomplete"
        if limited or unresolved
        else "review"
        if invalid or hits or corrections or polar or len(groups) > 1
        else "screened"
    )
    alternatives = _alternate_seats(stations, tol)
    captured = defaultdict(set)
    for a, b, _, _ in seats:
        captured[a].add(b)
        captured[b].add(a)
    reversible = [
        n for n in captured if len(captured[n]) >= 2 and not any(x["part"] == n for x in polar)
    ]
    if (alternatives or reversible) and status == "screened":
        status = "review"
    summary = {
        "other_concentric_seats_part_trial_shift_xyz_mm_neighbors": alternatives[:6],
        "check_side_or_phase_not_resolved_by_concentric_fit": reversible[:12],
        "status": status,
        "contact_tolerance_mm": tol,
        "invalid": invalid,
        "unresolved": unresolved[:6],
        "unmeasured_pairs": max(0, len(nearby) - max_pairs),
        "positive_volume_pairs": len(hits),
        "largest_mm3": hits[:10],
        "contact_groups": len(groups),
        "outside_largest_group": groups[1:7],
        "small_gaps_mm": gaps[:9],
        "possible_axis_offsets_move_first_xyz_mm_and_axis_count": corrections[:10],
        "direction_sensitive_check_ends_against_drawing": polar[:12],
        "coaxial_candidates_shared_length_radial_clearance_mm": seats[:9],
        "limits": "Candidate interfaces only. Check locating faces, handedness, repeated seat order and dimensions against the drawing. Clearances and press fits may be intentional. No proof of motion or correct assembly.",
    }
    return {
        "summary": summary,
        "groups": groups,
        "interference": hits,
        "unresolved": unresolved,
        "distance_mm": distances,
        "axis_offsets": corrections,
        "direction_checks": polar,
        "seats": seats,
        "alternate_seats": alternatives,
    }

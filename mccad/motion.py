"""Planar rotary motion. Cover a whole turn by bounded displacements of a rigid footprint."""

from itertools import product
from math import atan2, cos, degrees, hypot, pi, radians, sin


def corners(box):
    """Axis-aligned rectangle xmin, ymin, xmax, ymax in assembly mm."""
    return list(product(box[::2], box[1::2]))


def rotate(point, pivot, angle):
    x, y = point[0] - pivot[0], point[1] - pivot[1]
    c, s = cos(angle), sin(angle)
    return pivot[0] + x * c - y * s, pivot[1] + x * s + y * c


def swept_bounds(box, pivot, travel_deg):
    """Coordinate extrema occur at endpoints and at quarter turns of each corner radius."""
    if not 0 < abs(travel_deg) <= 360:
        raise ValueError("expected a nonzero turn of at most one revolution")
    lo, hi = sorted((0, radians(travel_deg)))
    points = []
    for point in corners(box):
        bearing = atan2(point[1] - pivot[1], point[0] - pivot[0])
        points.extend(rotate(point, pivot, a) for a in [lo, hi])
        for k in range(-6, 7):
            angle = k * pi / 2 - bearing
            if lo <= angle <= hi:
                points.append(rotate(point, pivot, angle))
    x, y = zip(*points, strict=True)
    return [min(x), min(y), max(x), max(y)]


def gap(box, pivot, angle, obstacle):
    """Largest separating projection. Positive values lower-bound Euclidean distance."""
    moving = [rotate(p, pivot, angle) for p in corners(box)]
    fixed = corners(obstacle)
    c, s = cos(angle), sin(angle)
    gaps = []
    for u, v in [(1, 0), (0, 1), (c, s), (-s, c)]:
        a = [x * u + y * v for x, y in moving]
        b = [x * u + y * v for x, y in fixed]
        gaps.extend((min(a) - max(b), min(b) - max(a)))
    return max(gaps)


def sweep(box, pivot, travel_deg, obstacle, clearance_mm, *, budget=1023):
    """Accept only when every subinterval has a separating axis with adequate margin."""
    if not 0 < abs(travel_deg) <= 360 or clearance_mm < 0:
        raise ValueError("invalid turn or clearance")
    radius = max(hypot(x - pivot[0], y - pivot[1]) for x, y in corners(box))
    stack = [(0.0, radians(travel_deg))]
    intervals = []
    for _ in range(budget):
        a, b = stack.pop()
        mid = (a + b) / 2
        margin = gap(box, pivot, mid, obstacle)
        # At every angle in [a,b] each point moves no farther from its midpoint pose
        # than this chord. Reuse the same separating axis throughout the interval.
        lower = margin - 2 * radius * sin(abs(b - a) / 4) - 1e-7
        if lower >= clearance_mm:
            intervals.append({"from_deg": degrees(a), "to_deg": degrees(b), "gap_bound_mm": lower})
            if not stack:
                return {"status": "clear", "intervals": intervals}
        elif margin < clearance_mm:
            return {
                "status": "overlap" if margin < 0 else "insufficient_margin",
                "at_deg": degrees(mid),
                "projected_gap_mm": margin,
            }
        elif abs(b - a) < 1e-10:
            break
        else:
            stack.extend([(mid, b), (a, mid)])
    return {"status": "unresolved"}

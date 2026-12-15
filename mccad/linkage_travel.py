"""Conservative interval bounds for a four-layer linkage with full-height posts."""

import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .linkage import FourBar, SpanMM, native, pose
from .validation import Strict

Grid = Annotated[float, Field(ge=-5000, le=5000, multiple_of=0.001)]
# Each part origin is rounded independently by at most sqrt(2)*0.0005 mm.
ROUNDING = 0.002
BUDGET = 8192


class Post(Strict):
    center_mm: list[Grid] = Field(min_length=2, max_length=2)
    radius_mm: SpanMM


class FourBarTravel(FourBar):
    input_deg: list[Annotated[float, Field(ge=-360, le=360)]] = Field(min_length=2, max_length=2)
    model_index: Literal[0] = 0
    pin_diameter_mm: SpanMM = 3.6
    posts: list[Post] = Field(default_factory=list, max_length=16)
    clearance_mm: float = Field(default=0.5, ge=0, le=100)
    resolution_deg: float = Field(default=0.01, ge=0.001, le=1)

    @model_validator(mode="after")
    def check_pins(self):
        if self.input_deg[0] == self.input_deg[1]:
            raise ValueError("Provide two distinct angles in travel order")
        if self.pin_diameter_mm + 2 * ROUNDING >= self.pin_bore_mm:
            raise ValueError("Leave radial pin clearance above the placement rounding bound")
        if any(
            round(v * 1000) % 2
            for v in [self.link_width_mm, self.pin_bore_mm, self.pin_diameter_mm]
        ):
            raise ValueError("Widths and diameters must have grid-aligned halves")
        return self


def closure(r):
    """The diagonal distance is monotone between multiples of 180 degrees."""
    start, end = r.input_deg
    event = pose(r, start)
    if event["status"] != "closed":
        return event, 0
    lo, hi = sorted(r.input_deg)
    g, k, l, m = r.ground_mm, r.crank_mm, r.coupler_mm, r.rocker_mm
    critical = [lo, hi] + [a for a in (-180, 0, 180) if lo < a < hi]
    for reach in (abs(l - m), l + m):
        cosine = (g * g + k * k - reach * reach) / (2 * g * k)
        if abs(cosine) <= 1 + 1e-12:
            theta = math.degrees(math.acos(min(1, max(-1, cosine))))
            critical.extend(a for a in [theta, -theta, 360 - theta, theta - 360] if lo < a < hi)
    minimum = 90
    for angle in sorted(critical, reverse=start > end):
        s = pose(r, angle)
        if s["status"] != "closed":
            return s, 0
        minimum = min(minimum, s["transmission_deg"])
    return None, minimum


LINKS = [("ground", 0, 3), ("crank", 0, 1), ("coupler", 1, 2), ("rocker", 3, 2)]
LAYERS = [(0, 1), (1, 2), (2, 3), (0, 3)]


def distances(r, points, sine):
    # Differentiating the two length constraints bounds the velocity of C
    # by |B'| / sin(transmission). All velocity bounds are mm per radian.
    h = r.link_width_mm / 2
    k = r.crank_mm
    corner = math.sqrt(2) * h
    vc = k / sine
    speeds = [
        0,
        k + corner,
        k + (k + vc) * (1 + corner / r.coupler_mm),
        vc * (1 + corner / r.rocker_mm),
    ]
    circles = [
        ("pin_" + name, p, r.pin_diameter_mm / 2, low, high, v)
        for name, p, (low, high), v in zip("abcd", points, LAYERS, [0, k, vc, 0])
    ]
    circles.extend(
        (f"post_{i + 1}", post.center_mm, post.radius_mm, 0, 3, 0) for i, post in enumerate(r.posts)
    )
    for i, (name, p, radius, low, high, speed) in enumerate(circles):
        for other, q, rad, bottom, top, v in circles[:i]:
            if high >= bottom and top >= low:
                yield math.dist(p, q) - radius - rad, v + speed, [other, name]
        for layer, (link, a, b) in enumerate(LINKS):
            if not low <= layer <= high or i in (a, b):
                continue
            start, end = points[a], points[b]
            span = math.dist(start, end)
            ux, uy = (end[0] - start[0]) / span, (end[1] - start[1]) / span
            dx, dy = p[0] - start[0], p[1] - start[1]
            x, y = ux * dx + uy * dy, ux * dy - uy * dx
            outside = math.hypot(max(0, -h - x, x - span - h), max(0, abs(y) - h))
            yield outside - radius, speeds[layer] + speed, [link, name]


def pinned(r, points):
    source = native(r, points)
    graph = source["graph"]
    step = r.thickness_mm + r.layer_gap_mm

    def add(name, p, radius, low, high):
        graph["features"][name] = {
            "op": "cylinder",
            "origin": [0, 0, 0],
            "radius": radius,
            "height": round(r.thickness_mm + step * (high - low), 3),
        }
        graph["parts"][name] = {"body": name, "density_kg_m3": 7850}
        graph["occurrences"][name] = {
            "part": name,
            "origin": [round(v, 3) for v in p] + [round(low * step, 3)],
        }

    for name, p, (low, high) in zip("abcd", points, LAYERS):
        add("pin_" + name, p, r.pin_diameter_mm / 2, low, high)
    for i, post in enumerate(r.posts):
        add(f"post_{i + 1}", post.center_mm, post.radius_mm, 0, 3)
    return source


def four_bar_travel(request: FourBarTravel) -> dict[str, object]:
    """Check closure on a directed interval then bound link and pin clearance to full-height posts and non-mating pins. Preview the returned witness or end pose with change_preview for solid checks."""
    r = request
    event, minimum = closure(r)
    info = {
        "scope": "Ideal rigid planar links on separate layers. Bores filled for non-mating clearance. Tests pins and full-height posts. Mating radial and adjacent axial gaps reported separately. No loads, joint retention or deflection. Preview STEP to confirm an envelope conflict.",
        "radial_gap_mm": (r.pin_bore_mm - r.pin_diameter_mm) / 2,
        "axial_gap_mm": r.layer_gap_mm,
        "placement_allowance_mm": ROUNDING,
        "required_clearance_mm": r.clearance_mm,
    }
    if event:
        return info | {
            "status": event["status"],
            "closure_event": event,
            "source": None,
            "checked_intervals": 0,
        }
    sine = math.sin(math.radians(minimum))
    start, end = r.input_deg
    stack = [(start, end)]
    count = 0
    uncertain = None
    hit = None
    closest = None
    certified = math.inf

    def sample(angle, delta):
        nonlocal closest, hit
        current = pose(r, angle)
        lower = math.inf
        for distance, speed, pair in distances(r, current["pivots_mm"], sine):
            lower = min(lower, distance - speed * delta - ROUNDING)
            if closest is None or distance < closest["gap_mm"]:
                closest = {"pair": pair, "input_deg": angle, "gap_mm": distance}
            if distance + ROUNDING < r.clearance_mm and (
                hit is None or abs(angle - start) < abs(hit - start)
            ):
                hit = angle
        return lower

    sample(start, 0)
    sample(end, 0)
    while stack and count < BUDGET:
        a, b = stack.pop()
        if hit is not None and abs(a - start) >= abs(hit - start):
            break
        count += 1
        mid = (a + b) / 2
        lower = sample(mid, math.radians(abs(a - b) / 2))
        if lower >= r.clearance_mm:
            certified = min(certified, lower)
        elif abs(a - b) <= r.resolution_deg:
            if uncertain is None:
                uncertain = [a, b]
        else:
            stack.extend([(mid, b), (a, mid)])
    if count >= BUDGET and stack and uncertain is None:
        uncertain = list(stack[-1])
    status = "blocked" if hit is not None else "unresolved" if uncertain else "clear"
    angle = end if status == "clear" else closest["input_deg"]
    return info | {
        "status": status,
        "checked_intervals": count,
        "minimum_transmission_deg": minimum,
        "first_violation_bracket_deg": [uncertain[0] if uncertain else start, hit]
        if hit is not None
        else None,
        "first_unresolved_deg": uncertain if status == "unresolved" else None,
        "certified_lower_bound_mm": certified if status == "clear" else None,
        "closest_sample": closest,
        "model_deg": angle,
        "source": pinned(r, pose(r, angle)["pivots_mm"]),
    }

"""Two assembly branches of a planar four-bar with a fixed horizontal ground."""

import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

SpanMM = Annotated[float, Field(gt=0, le=2000, multiple_of=0.001)]


class FourBar(Strict):
    ground_mm: SpanMM
    crank_mm: SpanMM
    coupler_mm: SpanMM
    rocker_mm: SpanMM
    input_deg: list[Annotated[float, Field(ge=-360, le=360)]] = Field(min_length=1, max_length=361)
    branch: Literal["left", "right"] = "left"
    model_index: int = Field(default=0, ge=0)
    link_width_mm: SpanMM = 12
    thickness_mm: SpanMM = 3
    pin_bore_mm: SpanMM = 4
    layer_gap_mm: SpanMM = 1

    @model_validator(mode="after")
    def geometry(self):
        if self.model_index >= len(self.input_deg):
            raise ValueError("Choose an existing pose index")
        if self.pin_bore_mm >= min(
            self.crank_mm, self.ground_mm, self.rocker_mm, self.coupler_mm, self.link_width_mm
        ):
            raise ValueError("A bore must fit inside the link and leave material between pins")
        return self


def pose(r, deg):
    angle = math.radians(deg)
    a = [0, 0]
    b = [r.crank_mm * math.cos(angle), r.crank_mm * math.sin(angle)]
    d = [r.ground_mm, 0]
    distance = math.dist(b, d)
    l, m = r.coupler_mm, r.rocker_mm
    result = {
        "input_deg": deg,
        "diagonal_mm": distance,
        "reach_margin_mm": min(distance - abs(l - m), l + m - distance),
    }
    if result["reach_margin_mm"] < -1e-8:
        return result | {"status": "unreachable"}
    if distance < 1e-8:
        return result | {"status": "indeterminate"}
    x = (distance**2 + l**2 - m**2) / (2 * distance)
    y = math.sqrt(max(0, l * l - x * x)) * (1 if r.branch == "left" else -1)
    u, v = (d[0] - b[0]) / distance, -b[1] / distance
    c = [b[0] + x * u - y * v, b[1] + x * v + y * u]
    cosine = max(-1, min(1, (l * l + m * m - distance**2) / (2 * l * m)))
    return result | {
        "status": "singular" if result["reach_margin_mm"] <= 1e-8 else "closed",
        "pivots_mm": [a, b, c, d],
        "transmission_deg": math.degrees(math.acos(abs(cosine))),
        "closure_error_mm": max(abs(l - math.dist(b, c)), abs(m - math.dist(c, d))),
    }


def native(r, points):
    a, b, c, d = points
    features, parts, occurrences = {}, {}, {}
    radius = r.link_width_mm / 2
    for z, (k, p, q, span) in enumerate(
        [
            ("ground", a, d, r.ground_mm),
            ("crank", a, b, r.crank_mm),
            ("coupler", b, c, r.coupler_mm),
            ("rocker", d, c, r.rocker_mm),
        ]
    ):
        stock = k + "_stock"
        features[stock] = {
            "op": "rectangle_extrude",
            "origin": [-radius, -radius, 0],
            "size": [span + 2 * radius, 2 * radius],
            "height": r.thickness_mm,
        }
        for i, center in enumerate([0, span]):
            tool = f"{k}_tool_{i}"
            cut = f"{k}_cut_{i}"
            features[tool] = {
                "op": "cylinder",
                "origin": [center, 0, -1],
                "radius": r.pin_bore_mm / 2,
                "height": r.thickness_mm + 2,
            }
            features[cut] = {"op": "cut", "stock": stock, "tool": tool}
            stock = cut
        parts[k] = {"body": stock, "density_kg_m3": 2700}
        ux, uy = (q[0] - p[0]) / span, (q[1] - p[1]) / span
        occurrences[k] = {
            "part": k,
            "origin": [round(p[0], 3), round(p[1], 3), z * (r.thickness_mm + r.layer_gap_mm)],
            "rotation": [[ux, -uy, 0], [uy, ux, 0], [0, 0, 1]],
        }
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": parts,
            "occurrences": occurrences,
        },
    }


def four_bar_solve(request: FourBar) -> dict[str, object]:
    """Solve the left or right circle intersection relative to B→D. Return each sampled closure and an editable four-link CAD source for the chosen regular pose. Use change_preview to build STEP."""
    poses = [pose(request, a) for a in request.input_deg]
    selected = poses[request.model_index]
    return {
        "poses": poses,
        "all_closed": all(x["status"] == "closed" for x in poses),
        "source": native(request, selected["pivots_mm"])
        if selected["status"] == "closed"
        else None,
        "scope": "Discrete XY pin centers with ideal pivots. CAD origins rounded to 0.001 mm. One static pose with separate link layers and nominal 2700 kg/m³ density. No pins, retention, full swept collision or load qualification.",
    }

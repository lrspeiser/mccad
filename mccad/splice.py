"""Choose and drill a blind-riveted lap joint for independent planar loads."""

import json
from itertools import product
from math import hypot, pi
from typing import Literal

from pydantic import Field, model_validator

from .api import worker
from .packages import save, sha
from .patterns import batches
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .rivets import INCH, RIVETS
from .stock import SHEETS
from .validation import Strict

STOCK = {s.sku: s for s in SHEETS if s.material == "6061_t6"}
RHO = 2700


class EdgeLoad(Strict):
    fx_n: float = Field(ge=-5000, le=5000)
    fy_n: float = Field(ge=-5000, le=5000)


class AccessZone(Strict):
    x_mm: float = Field(ge=0, le=340)
    y_mm: float = Field(ge=0, le=165)
    radius_mm: float = Field(gt=0, le=120)


class Splice(Requirement):
    kind: Literal["join_panels.v1"]
    span_mm: int = Field(ge=120, le=340)
    width_mm: int = Field(ge=42, le=165)
    upper_mm: float = Field(
        ge=1, le=3.175, multiple_of=0.001, description="Thickness of 6061-T6 aluminum on hand"
    )
    min_overlap_mm: int = Field(default=24, ge=24, le=100)
    max_overlap_mm: int = Field(default=72, ge=24, le=100)
    min_count: int = Field(default=2, ge=2, le=6)
    max_count: int = Field(default=6, ge=2, le=6)
    loads: list[EdgeLoad] = Field(
        min_length=1,
        max_length=3,
        description="Separate in-plane forces spread over the left edge. The right edge is fixed.",
    )
    min_strength_ratio: float = Field(
        ge=1, le=20, description="Required catalog shear strength divided by calculated pin force"
    )
    max_bearing_mpa: float = Field(gt=0, le=500)
    max_displacement_mm: float = Field(gt=0, le=5)
    max_plate_stress_mpa: float = Field(gt=0, le=500)
    check_rivet_loss: bool = False
    sheet_tolerance_mm: float = Field(
        ge=0, le=0.4, description="Absolute thickness tolerance on each blank"
    )
    hole_tolerance_mm: float = Field(ge=0, le=0.5, description="Absolute diameter tolerance")
    position_tolerance_mm: float = Field(
        ge=0, le=1, description="Common radial placement error for match-drilled holes"
    )
    mismatch_mm: float = Field(
        ge=0, le=1, description="Maximum radial offset of the second hole from the first"
    )
    tool_radius_mm: float = Field(
        gt=0, le=35, description="Circular nose clearance above the seated head"
    )
    blind_space_mm: float = Field(gt=0, le=150)
    reach_allowance_mm: float = Field(
        ge=0, le=10, description="Added allowance on nominal blind-side projection"
    )
    keepouts: list[AccessZone] = Field(default_factory=list, max_length=10)
    quantity: int = Field(default=1, ge=1, le=500)
    backend: Literal["cpu", "metal"] = "cpu"
    objectives = ("modeled_mass_g", "count", "screen_utilization", "overlap_mm")
    compare_by = ("count", "rivet")
    limitations = (
        "Two 6061-T6 panels in plane stress. Forces at the left edge. Fixed right edge. Screened static cases only.",
        "Mean hole translations are tied without slip or local couples. No bending from lap eccentricity, peel, contact, pull-through, fatigue or setting simulation.",
        "Published single-shear values are references. User-supplied limits, actual stock, installation space, joint strength and tooling require validation.",
        "Rivets are maximum diameter clearance envelopes at nominal reach before setting. Their modeled volume estimates mass, excludes the pull stem and does not describe the formed tail.",
        "Purchase list assumes upper stock on hand. Confirm stock, tolerances, prices and rivet pack quantities before fabrication.",
    )

    @model_validator(mode="after")
    def feasible_domain(self):
        if self.max_overlap_mm > self.span_mm - 40 or self.min_overlap_mm > self.max_overlap_mm:
            raise ValueError("invalid overlap range or too little free panel")
        if self.max_count < self.min_count or (self.check_rivet_loss and self.max_count < 3):
            raise ValueError("require at least two remaining rivets")
        if any(hypot(f.fx_n, f.fy_n) < 0.1 for f in self.loads):
            raise ValueError("require a force of at least 0.1 N")
        if any(k.x_mm > self.span_mm or k.y_mm > self.width_mm for k in self.keepouts):
            raise ValueError("access zone outside envelope")
        return self

    def candidates(self):
        options = []
        for stock, rivet in product(STOCK.values(), RIVETS.values()):
            t = stock.thickness_mm
            single = stack_checks(self, t, rivet)
            options.append((stock, rivet, single))
        for name, overlap, points, peak, spacing, edge, access in batches(self):
            n = len(points)
            length = (self.span_mm + overlap) / 2
            for stock, rivet, stack in options:
                t = stock.thickness_mm
                area = length * self.width_mm - n * pi * (rivet.drill_mm / 2) ** 2
                volume = (
                    pi
                    / 4
                    * (rivet.body_mm**2 * rivet.reach_mm + rivet.flange_mm**2 * rivet.head_mm)
                )
                mass = (area * (self.upper_mm + t) + n * volume) * RHO * 1e-6
                checks = [
                    *stack,
                    *pattern_checks(self, rivet, spacing, edge, access),
                    *load_checks(self, rivet, peak),
                    Check("mass_g", mass, self.max_mass_g),
                ]
                p = {
                    "rivet": rivet.sku,
                    "sheet_sku": stock.sku,
                    "lower_mm": t,
                    "overlap_mm": overlap,
                    "length_mm": length,
                    "pattern": name,
                    "holes_mm": points,
                    "count": n,
                    "diameter_mm": rivet.drill_mm,
                    "area_mm2": area,
                    "screen_peak_n": peak,
                }
                yield Candidate(p, checks, (mass, n, peak / rivet.series.shear_n, overlap))

    def source(self, trial):
        return Custom(kind="custom.v1", graph=model(self, trial.parameters))

    def verify(self, root, trial, built):
        p = trial.parameters
        rivet = RIVETS[p["rivet"]]
        save(
            root,
            "splice.json",
            {
                "version": "splice.v1",
                "requirement": self.model_dump(),
                "design": p,
                "rivet": rivet.record(),
                "stock": STOCK[p["sheet_sku"]].record(),
                "sha256": {
                    k: sha(root / k)
                    for k in [
                        "assembly.step",
                        "part-upper.step",
                        "part-lower.step",
                        "part-rivet.step",
                        "plan.json",
                    ]
                },
                "limitations": list(self.limitations),
            },
        )
        worker("splice_check", root)
        fit = json.loads((root / "fit.json").read_text())
        worker("splice_fea", root)
        result = json.loads((root / "elastic.json").read_text())
        checks = [
            Check("modeled_mass_error_g", abs(trial.score[0] - built["mass_g"]), 1e-4),
            Check("fit_violations", len(fit["violations"]), 0),
            Check("screen_error_n", abs(fit["screen_peak_n"] - p["screen_peak_n"]), 1e-5),
        ]
        peak = max(result["peak_pin_n"], fit["screen_peak_n"])
        checks.extend(load_checks(self, rivet, peak))
        checks.extend(
            [
                Check("plate_stress_mpa", result["peak_vm_mpa"], self.max_plate_stress_mpa),
                Check("displacement_mm", result["max_motion_mm"], self.max_displacement_mm),
                Check("motion_mesh_change", result["motion_change"], 0.05),
                Check("pin_force_mesh_change", result["peak_change"], 0.05),
            ]
        )
        built["splice"] = {
            "rivet": rivet.sku,
            "count": p["count"],
            "screen_peak_n": p["screen_peak_n"],
            "fea_peak_n": result["peak_pin_n"],
            "peak_n": peak,
            "catalog_strength_ratio": rivet.series.shear_n / peak,
            "worst_case": result["worst_case"],
            "fit": fit,
            "hardware_qualified": False,
        }
        return checks


def stack_checks(spec, t, rivet):
    series = rivet.series
    low, high = rivet.grip_in
    total = spec.upper_mm + t
    error = 2 * spec.sheet_tolerance_mm
    lo = rivet.drill_mm - spec.hole_tolerance_mm
    hi = rivet.drill_mm + spec.hole_tolerance_mm
    return [
        Check("grip_min_mm", round(total - error, 6), round(low * INCH, 6), True),
        Check("grip_max_mm", round(total + error, 6), round(high * INCH, 6)),
        Check("hole_min_mm", round(lo, 6), round(series.hole_in[0] * INCH, 6), True),
        Check("hole_max_mm", round(hi, 6), round(series.hole_in[1] * INCH, 6)),
        Check("registration_mm", round((lo - rivet.body_mm) / 2, 6), spec.mismatch_mm, True),
        Check(
            "blind_space_mm",
            round(rivet.reach_mm - total + error + spec.reach_allowance_mm, 6),
            spec.blind_space_mm,
        ),
        Check("nose_radius_mm", spec.tool_radius_mm, rivet.flange_mm / 2, True),
    ]


def pattern_checks(spec, rivet, spacing, edge, access):
    radial = spec.position_tolerance_mm + spec.mismatch_mm
    return [
        Check(
            "edge_mm",
            round(edge - radial, 6),
            2 * max(rivet.body_mm, rivet.series.diameter_in * INCH),
            True,
        ),
        Check(
            "pitch_mm",
            round(spacing - 2 * radial, 6),
            spec.tool_radius_mm + rivet.flange_mm / 2,
            True,
        ),
        Check("nose_access_mm", round(access - radial, 6), spec.tool_radius_mm, True),
    ]


def load_checks(spec, rivet, peak):
    return [
        Check("strength_ratio", rivet.series.shear_n / peak, spec.min_strength_ratio, True),
        Check(
            "bearing_mpa",
            peak / (rivet.series.body_in[0] * INCH * (spec.upper_mm - spec.sheet_tolerance_mm)),
            spec.max_bearing_mpa,
        ),
    ]


def model(spec, p):
    rivet = RIVETS[p["rivet"]]
    features, parts, occ = {}, {}, {}
    start = spec.span_mm - p["length_mm"]
    frames = {"pattern": {"origin": [0, 0, spec.upper_mm]}}
    for key, x, z, t in [
        ("upper", 0, 0, spec.upper_mm),
        ("lower", start, -p["lower_mm"], p["lower_mm"]),
    ]:
        last = key + "_blank"
        features[last] = {
            "op": "box",
            "origin": [0, 0, 0],
            "size": [p["length_mm"], spec.width_mm, t],
        }
        for i, (u, v) in enumerate(p["holes_mm"]):
            tool = f"{key}_tool_{i}"
            features[tool] = {
                "op": "cylinder",
                "origin": [u - x, v, -1],
                "radius": p["diameter_mm"] / 2,
                "height": round(t + 2, 3),
            }
            cut = f"{key}_hole_{i}"
            features[cut] = {"op": "cut", "stock": last, "tool": tool}
            last = cut
        parts[key] = {"body": last, "density_kg_m3": RHO}
        occ[key] = {"part": key, "origin": [x, 0, z]}
    features["shaft"] = {
        "op": "cylinder",
        "origin": [0, 0, -rivet.reach_mm],
        "height": rivet.reach_mm,
        "radius": rivet.body_mm / 2,
    }
    features["head"] = {
        "op": "cylinder",
        "origin": [0, 0, 0],
        "height": rivet.head_mm,
        "radius": rivet.flange_mm / 2,
    }
    features["rivet"] = {"op": "fuse", "left": "shaft", "right": "head"}
    parts["rivet"] = {"body": "rivet", "density_kg_m3": RHO}
    for i, xy in enumerate(p["holes_mm"]):
        occ[f"pin_{i}"] = {"part": "rivet", "frame": "pattern", "origin": [*xy, 0]}
    return {
        "version": "model.v1",
        "unit": "mm",
        "features": features,
        "parts": parts,
        "occurrences": occ,
        "frames": frames,
    }

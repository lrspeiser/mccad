"""Interface-driven topology synthesis for in-plane loads on a cut aluminum sheet."""

import csv
import json
from dataclasses import dataclass
from itertools import combinations
from math import dist, hypot, pi
from typing import Literal

from pydantic import Field, model_validator

from .api import worker
from .fastener_loads import JointLimits, joint_report, point_checks
from .joints import SCREWS, WASHER, add_hardware
from .packages import save, sha
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .sequence import assemble
from .stock import SHEETS
from .validation import Strict

BORE = 2.25
E = 68900
NU = 0.33
SHEET = {s.sku: s for s in SHEETS if s.material == "6061_t6"}
FRACTIONS = (24, 32, 42, 56, 70)
CUTOFFS = (0.40, 0.56)
STACK_TOL = 0.3


class SiteXY(Strict):
    x_mm: int = Field(ge=0, le=240)
    y_mm: int = Field(ge=0, le=180)

    @property
    def xy(self):
        return [self.x_mm, self.y_mm]


class ForcePort(SiteXY):
    fx_n: float = Field(ge=-500, le=500)
    fy_n: float = Field(ge=-500, le=500)


class Reserve(SiteXY):
    radius_mm: float = Field(ge=1, le=120)


@dataclass(frozen=True)
class Proposal(Candidate):
    loops: list
    evolution: dict


class Transfer(Requirement):
    kind: Literal["transfer_load.v1"]
    width_mm: int = Field(ge=60, le=240, multiple_of=4)
    height_mm: int = Field(ge=40, le=180, multiple_of=4)
    anchors: list[SiteXY] = Field(min_length=2, max_length=5)
    loads: list[ForcePort] = Field(
        min_length=1,
        max_length=3,
        description="Each port defines a separate static load case in the XY plane.",
    )
    keepouts: list[Reserve] = Field(default_factory=list, max_length=6)
    clearance_mm: float = Field(default=2, ge=0.5, le=15)
    max_motion_mm: float = Field(gt=0, le=10)
    max_stress_mpa: float = Field(
        gt=0,
        le=200,
        description="Limit on sampled elastic von Mises stress, including hole regions.",
    )
    joint_limits: JointLimits = Field(default_factory=JointLimits)
    max_shear_mpa: float | None = Field(
        default=None,
        gt=0,
        le=1000,
        description="Limit on maximum sampled shear across all orientations including the out-of-plane principal direction.",
    )
    min_engagement_mm: float = Field(default=5, ge=1, le=12)
    tapped_depth_mm: float = Field(default=8, ge=2, le=20)
    quantity: int = Field(default=1, ge=1, le=1000)
    objectives = ("installed_mass_g", "outline_vertices")
    compare_by = ("fraction_pct", "sheet_sku")
    limitations = (
        "Independent in-plane static cases only. Idealized rigid anchor holes and distributed bore loads. No contact, bolt, thread strength or friction solve.",
        "Small-strain plane stress. No out-of-plane loads, self-weight, buckling, fatigue, residual stress, impact or physical validation.",
        "Uniform 6061-T6 reference properties. Applied limits are design inputs, not certified material allowables.",
        "Assumes flush external M4 tapped faces at every bore. Includes bolts and washers. Site, tolerances, tooling, cutting process and prices require review.",
    )

    @property
    def sites(self):
        return [*self.anchors, *self.loads]

    @model_validator(mode="after")
    def interfaces(self):
        for point in [*self.sites, *self.keepouts]:
            if point.x_mm > self.width_mm or point.y_mm > self.height_mm:
                raise ValueError("site outside sheet envelope")
        if any(hypot(p.fx_n, p.fy_n) < 0.1 for p in self.loads):
            raise ValueError("load must be at least 0.1 N")
        if any(dist(p.xy, q.xy) < 17 for p, q in combinations(self.sites, 2)):
            raise ValueError("separate mounting centres by at least 17 mm")
        return self

    def candidates(self):
        from .density import Domain, outline

        domain = Domain(self)
        hashes = set()
        for fraction in FRACTIONS:
            outcome = domain.run(fraction / 100)
            for threshold in CUTOFFS:
                profile = outline(domain, outcome[0], threshold) if outcome is not None else None
                duplicate = profile and profile.shape_hash in hashes
                if profile:
                    hashes.add(profile.shape_hash)
                for sheet in SHEET.values():
                    initial = {
                        "fraction_pct": fraction,
                        "cutoff": threshold,
                        "sheet_sku": sheet.sku,
                    }
                    if profile is None or duplicate:
                        yield Candidate(
                            initial,
                            [
                                Check(
                                    "duplicate_profile" if duplicate else "no_connected_profile",
                                    1,
                                    0,
                                )
                            ],
                            (0, 0),
                        )
                        continue
                    gauge = sheet.thickness_mm
                    length = next(
                        (
                            n
                            for n in sorted(SCREWS)
                            if n - gauge - 1 - STACK_TOL >= self.min_engagement_mm
                        ),
                        max(SCREWS),
                    )
                    grip = length - gauge - 1
                    count = len(self.sites)
                    area = profile.area - count * pi * BORE**2
                    mass = area * gauge * sheet.density_kg_m3 * 1e-6 + count * (
                        SCREWS[length].mass_g + WASHER.mass_g
                    )
                    params = initial | {
                        "thickness_mm": gauge,
                        "screw_mm": length,
                        "profile_sha256": profile.shape_hash,
                        "area_mm2": area,
                        "windows": len(profile.loops) - 1,
                        "obstacle_gap_mm": profile.clearance,
                    }
                    checks = [
                        *point_checks(self, gauge),
                        Check("installed_mass_g", mass, self.max_mass_g),
                        Check("engagement_mm", grip - STACK_TOL, self.min_engagement_mm, True),
                        Check("required_tap_mm", grip + STACK_TOL, self.tapped_depth_mm),
                    ]
                    yield Proposal(
                        params,
                        checks,
                        (mass, sum(map(len, profile.loops))),
                        profile.loops,
                        outcome[1],
                    )

    def source(self, trial):
        p = trial.parameters
        t = p["thickness_mm"]
        features = {}
        sites = {}
        graph = {
            "version": "model.v1",
            "unit": "mm",
            "features": features,
            "parts": {},
            "occurrences": sites,
        }

        def cut(stock, tool):
            result = tool + "_cut"
            features[result] = {"op": "cut", "stock": stock, "tool": tool}
            return result

        body = "profile_0"
        for i, loop in enumerate(trial.loops):
            name = f"profile_{i}"
            features[name] = {
                "op": "extrude",
                "z": -1 if i else 0,
                "profile": loop,
                "height": round(t + 2, 3) if i else t,
            }
            body = name if not i else cut(body, name)
        add_hardware(graph, p["screw_mm"], with_nut=False)
        for i, point in enumerate(self.sites):
            name = f"bore_{i}"
            features[name] = {
                "op": "cylinder",
                "origin": [*point.xy, -1],
                "radius": BORE,
                "height": round(t + 2, 3),
            }
            body = cut(body, name)
            sites[f"washer_{i}"] = {"part": "m4_washer", "origin": [*point.xy, t]}
            sites[f"screw_{i}"] = {"part": "m4_screw", "origin": [*point.xy, round(t + 1, 3)]}
        graph["parts"]["web"] = {"body": body, "density_kg_m3": SHEET[p["sheet_sku"]].density_kg_m3}
        sites["web"] = {"part": "web", "origin": [0, 0, 0]}
        return Custom(kind="custom.v1", graph=graph)

    def verify(self, root, trial, built):
        p = trial.parameters
        save(root, "evolution.json", trial.evolution)
        save(
            root,
            "load.json",
            {
                "version": "transfer.v1",
                "requirement": self.model_dump(),
                "parameters": p,
                "young_mpa": E,
                "nu": NU,
                "step_sha256": sha(root / "part-web.step"),
                "assumptions": list(self.limitations),
            },
        )
        worker("transfer_check", root)
        fit = json.loads((root / "fit.json").read_text())
        worker("plane", root)
        analysis = json.loads((root / "plane.json").read_text())
        checks = [
            Check("mass_error_g", abs(built["mass_g"] - trial.score[0]), 1e-4),
            Check("obstructions", fit["obstructions"], 0),
            Check("seated_joints", fit["joints"], len(self.sites), True),
        ]
        for scenario in (analysis, *analysis.get("missing_anchors", [])):
            prefix = "without_" + scenario["missing"] + "." if "missing" in scenario else ""
            for i, (a, b) in enumerate(
                zip(scenario["coarse"]["cases"], scenario["fine"]["cases"], strict=True)
            ):
                checks.extend(
                    [
                        Check(
                            f"{prefix}load_{i}.motion_mm",
                            max(a["motion_mm"], b["motion_mm"]),
                            self.max_motion_mm,
                        ),
                        Check(
                            f"{prefix}load_{i}.peak_mpa",
                            max(a["peak_mpa"], b["peak_mpa"]),
                            self.max_stress_mpa,
                        ),
                        Check(
                            f"{prefix}load_{i}.motion_mesh_change",
                            abs(a["motion_mm"] / b["motion_mm"] - 1),
                            0.03,
                        ),
                    ]
                )
                if self.max_shear_mpa is not None:
                    checks.append(
                        Check(
                            f"{prefix}load_{i}.max_shear_mpa",
                            max(a["peak_max_shear_mpa"], b["peak_max_shear_mpa"]),
                            self.max_shear_mpa,
                        )
                    )
        joints, extra = joint_report(self, fit, analysis)
        checks.extend(extra)
        joints.update(
            plate_sha256=sha(root / "part-web.step"), assembly_sha256=fit["assembly_sha256"]
        )
        save(root, "joints.json", joints)
        built["joints"] = joints
        plan = json.loads((root / "plan.json").read_text())
        save(
            root,
            "sequence.json",
            assemble(
                plan,
                [
                    ("Cut plate", 0.2, 1.6, [([["web"]], (0, -320, -25), 0, 0)]),
                    (
                        "Washers",
                        1.65,
                        3,
                        [([[f"washer_{i}"] for i in range(len(self.sites))], (0, 0, 185), 0.4, 0)],
                    ),
                    (
                        "Socket head screws",
                        3.1,
                        5,
                        [([[f"screw_{i}"] for i in range(len(self.sites))], (0, 0, 230), 0.6, 1.5)],
                    ),
                ],
                6,
            ),
        )
        built["topology"] = {
            "fit": fit,
            "cases": analysis["fine"]["cases"],
            "batch_usd_cents": purchases(root, self, p),
        }
        return checks


def purchases(root, spec, p):
    stock = SHEET[p["sheet_sku"]]
    nesting = stock.nest(spec.width_mm, spec.height_mm, spec.quantity)
    count = len(spec.sites) * spec.quantity
    rows = [
        stock.record()
        | {"quantity": nesting["sheets"], "subtotal_usd_cents": nesting["subtotal_usd_cents"]},
        SCREWS[p["screw_mm"]].order(count),
        WASHER.order(count),
    ]
    save(
        root,
        "procurement.json",
        {"items": rows, "blank_layout": nesting, "omissions": list(spec.limitations)},
    )
    with (root / "buy.csv").open("w", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "vendor",
                "sku",
                "quantity",
                "unit",
                "price_usd_cents",
                "subtotal_usd_cents",
                "url",
                "observed",
                "status",
            ],
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)
    return sum(r["subtotal_usd_cents"] for r in rows)

"""Static demand on a reduced rectangular section, joints and support polygon.
Caller-supplied limits are project requirements. No capacity is inferred from species.
"""

from math import isclose

from pydantic import Field

from .requirements import Check
from .study import G
from .validation import Strict

HANDBOOK = "https://www.fpl.fs.usda.gov/documnts/fplgtr/fplgtr190/chapter_05.pdf#page=4"
# FPL-GTR-190 Table 5–3a, clear specimens at 12% MC, kPa converted to MPa.
# Average modulus of rupture, shear parallel to grain, compression perpendicular
# to grain at proportional limit. Informational only. Never used for pass/fail.
CLEAR_WOOD = {"walnut": (101, 9.4, 7), "maple": (109, 16.1, 10.1), "ash": (106, 13.2, 8)}


class StandLoads(Strict):
    payload_factor: float = Field(
        default=1,
        ge=1,
        le=10,
        description="Required static payload multiple, deck weight unchanged",
    )
    max_bending_mpa: float | None = Field(default=None, gt=0, le=1000)
    max_deck_shear_mpa: float | None = Field(default=None, gt=0, le=1000)
    max_seat_bearing_mpa: float | None = Field(default=None, gt=0, le=1000)
    push_n: float = Field(
        default=0,
        ge=0,
        le=1000,
        description="Separate horizontal load at deck height toward the front, with nominal payload",
    )
    min_static_friction: float | None = Field(default=None, gt=0, le=3)
    max_mean_bond_shear_mpa: float | None = Field(default=None, gt=0, le=1000)


def vertical(d, g, net, span, modulus, density, kg, factor):
    """Simply supported span. Central payload plus full-thickness uniform self weight."""
    point = kg * factor * G
    distributed = d * g * density * 1e-9 * G * span
    reaction = (point + distributed) / 2
    moment = span * (point / 4 + distributed / 8)
    ei = modulus * d * net**3 / 12
    return {
        "payload_factor": factor,
        "payload_kg": kg * factor,
        "span_weight_n": distributed,
        "reaction_n": reaction,
        "moment_nmm": moment,
        "sag_mm": (point / 48 + 5 * distributed / 384) * span**3 / ei,
        "bending_mpa": 6 * moment / (d * net**2),
        "deck_shear_mpa": 1.5 * reaction / (d * net),
        "seat_bearing_mpa": reaction / (g * d),
    }


def evaluate(task, *, mass_g, d, g, net, span, h, modulus, density):
    """Evaluate explicit vertical service and horizontal push separately."""
    limits = task.loads
    kg = task.display_mass_kg
    demand = vertical(d, g, net, span, modulus, density, kg, limits.payload_factor)
    gap = h + task.housing_bottom_mm - task.laptop_top_mm - task.allowance_mm - demand["sag_mm"]
    weight = (mass_g / 1000 + kg) * G
    push = {
        "push_n": limits.push_n,
        "system_weight_n": weight,
        "overturning_nmm": limits.push_n * h,
        "restoring_nmm": weight * d / 2,
        "required_static_friction": limits.push_n / weight,
        "mean_bond_shear_mpa": limits.push_n / (2 * g * d),
    }
    checks = []
    if limits.payload_factor > 1:
        checks.extend(
            [
                Check("factored_sag_mm", demand["sag_mm"], task.max_sag_mm),
                Check("factored_gap_mm", gap, task.min_gap_mm, True),
            ]
        )
    for name in ("bending_mpa", "deck_shear_mpa", "seat_bearing_mpa", "mean_bond_shear_mpa"):
        limit = getattr(limits, "max_" + name)
        if limit is not None:
            checks.append(Check(name, (push if name in push else demand)[name], limit))
    if limits.push_n:
        checks.append(Check("overturning_nmm", push["overturning_nmm"], push["restoring_nmm"]))
        if limits.min_static_friction is not None:
            checks.append(
                Check(
                    "required_static_friction",
                    push["required_static_friction"],
                    limits.min_static_friction,
                )
            )
    return demand, push, checks


def report(task, wood, dimensions, solve):
    demand, push, checks = evaluate(task, **dimensions)
    cases = []
    for factor in sorted({1, 1.5, 2, task.loads.payload_factor}):
        row = vertical(
            *(dimensions[k] for k in ("d", "g", "net", "span", "modulus", "density")),
            task.display_mass_kg,
            factor,
        )
        result = solve(row["payload_kg"])
        if not all(
            isclose(v, row["reaction_n"], abs_tol=1e-6) for v in result["reaction_n"]
        ) or not isclose(row["sag_mm"], result["sag_mm"], abs_tol=1e-6):
            raise ArithmeticError("beam equilibrium or displacement mismatch")
        row["within_sag_target"] = row["sag_mm"] <= task.max_sag_mm
        row["beam_reactions_n"] = result["reaction_n"]
        cases.append(row)
    unknown = [
        name
        for name in (
            "max_bending_mpa",
            "max_deck_shear_mpa",
            "max_seat_bearing_mpa",
            "min_static_friction",
            "max_mean_bond_shear_mpa",
        )
        if getattr(task.loads, name) is None
    ]
    return {
        "version": "stand-stress.v1",
        "dimensions": dimensions,
        "inputs": task.loads.model_dump(),
        "required_case": demand,
        "vertical_cases": cases,
        "front_push_at_nominal_load": push if task.loads.push_n else None,
        "additional_checks": [c.evidence() for c in checks],
        "unprovided_limits": unknown,
        "hardware_qualified": False,
        "clear_specimen_reference_only": {
            "species": wood,
            "moisture_pct": 12,
            "rupture_mpa": CLEAR_WOOD[wood][0],
            "shear_parallel_mpa": CLEAR_WOOD[wood][1],
            "perpendicular_proportional_limit_mpa": CLEAR_WOOD[wood][2],
            "source": HANDBOOK,
        },
        "scope": "Static span only. Mean bearing and nominal full-area bond shear. No strength rating, notch concentration, peel, racking, creep, impact, delamination or measured friction. Push assumes a rigid assembly and centered load.",
    }

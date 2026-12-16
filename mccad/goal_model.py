"""An explicit design space for discrete product handling. No embedded robot data."""

import itertools
import math
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .revisions import Branch, Project, Sha
from .validation import Strict

Name = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")]
Time = Annotated[float, Field(ge=0, le=120, multiple_of=0.25)]
Dimension = Annotated[float, Field(gt=0, le=10000)]
Box = Annotated[list[Dimension], Field(min_length=3, max_length=3)]
STAGES = ("inlet", "storage", "transfer", "outlet")
SERVICE = ("inlet", "transfer", "outlet")
LIMITS = ("mass_kg", "watts", "cost", "length_mm", "width_mm", "height_mm")


class Resource(Strict):
    name: Name
    mass_kg: float = Field(ge=0, le=1e6)
    watts: float = Field(ge=0, le=1e7)
    cost: float = Field(ge=0, le=1e8)
    size_mm: Box = Field(description="Single module [length along flow, width, height] in mm.")


class Station(Resource):
    rate: float = Field(gt=0, le=1000, description="Items per second per lane when running.")
    max_lanes: int = Field(ge=1, le=4, default=2)
    stops_per_min: float = Field(ge=0, le=60, default=0)
    recovery_s: float = Field(default=1, ge=0, le=120)


class Storage(Resource):
    capacity: int = Field(ge=1, le=100000, description="Usable input buffer in whole items.")


class Caps(Strict):
    mass_kg: float | None = Field(default=None, ge=0)
    watts: float | None = Field(default=None, ge=0)
    cost: float | None = Field(default=None, ge=0)
    length_mm: float | None = Field(default=None, gt=0)
    width_mm: float | None = Field(default=None, gt=0)
    height_mm: float | None = Field(default=None, gt=0)


class Mission(Strict):
    mode: Literal["cycle", "continuous", "burst"] = "cycle"
    collect_s: Time = 6
    travel_s: Time = 2
    deliver_s: Time = 4
    supply_per_s: float = Field(default=100, gt=0, le=10000)
    preload: int = Field(default=12, ge=1, le=100000, description="Burst only")
    sphere_diameter_mm: Dimension | None = Field(
        default=None,
        description="If specified, screen spherical products for storage span and total volume. This cannot prove packing.",
    )
    staging_slots: int = Field(default=4, ge=1, le=10000)
    yield_fraction: float = Field(default=1, gt=0, le=1)
    speed_spread: float = Field(default=0.15, ge=0, le=0.9)
    objective: Literal["mean", "lower_decile"] = "mean"
    target_per_s: float | None = Field(default=None, gt=0, le=100000)

    @property
    def duration(self):
        return self.deliver_s + (self.collect_s + self.travel_s if self.mode == "cycle" else 0)

    @model_validator(mode="after")
    def valid(self):
        if not self.deliver_s or (self.mode == "cycle" and not self.collect_s):
            raise ValueError("Use positive delivery and, for cycles, collection time")
        if self.duration > 120:
            raise ValueError("Maximum modeled interval is 120 s")
        return self


Stations = Annotated[list[Station], Field(min_length=1, max_length=5)]


class Goal(Strict):
    title: Name
    goal: str = Field(min_length=1, max_length=1200)
    item: Name
    mission: Mission = Field(default_factory=Mission)
    inlet: Stations
    storage: list[Storage] = Field(min_length=1, max_length=5)
    transfer: Stations
    outlet: Stations
    limits: Caps = Field(default_factory=Caps)
    assumptions: list[str] = Field(min_length=1, max_length=12)
    evidence: list[str] = Field(default_factory=list, max_length=12)
    gap_mm: float = Field(default=5, ge=0, le=500)
    seed: int = Field(default=17, ge=0, le=2147483647)
    trials: int = Field(default=24, ge=8, le=128)
    simulation_limit: int | None = Field(
        default=None,
        ge=1,
        le=768,
        exclude_if=lambda x: x is None,
        description="Explicit maximum search simulations, subject to 25 million trial steps. Leave out for a fast initial pass.",
    )
    finalists: int = Field(default=6, ge=2, le=12)

    @model_validator(mode="after")
    def valid(self):
        for note in self.assumptions + self.evidence:
            if not 1 <= len(note.strip()) <= 400:
                raise ValueError("Use short, explicit source notes and assumptions")
        for stage in STAGES:
            options = getattr(self, stage)
            if len({o.name.casefold().strip() for o in options}) != len(options):
                raise ValueError(f"Use distinct {stage} names")
        if combinations(self) > 12000:
            raise ValueError("Limit search to 12,000 combinations")
        return self


class GoalRequest(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha | None = None
    study: Goal


def combinations(g):
    return math.prod(sum(getattr(o, "max_lanes", 1) for o in getattr(g, stage)) for stage in STAGES)


def decompose(g):
    m = g.mission
    return {
        "goal": g.goal,
        "measure": f"{m.objective} accepted {g.item}/s over {m.duration:g} s",
        "mission": m.model_dump(),
        "decisions": [
            {"function": s, "options": [o.name for o in getattr(g, s)], "verify": detail}
            for s, detail in zip(
                STAGES,
                (
                    "Measure accepted arrivals during collection, including missed items.",
                    "Measure usable buffer volume, residual stock and blockage under motion.",
                    "Time transfer and restart with uneven loads and independent lane stops.",
                    "Count successful exits and losses over the full operating interval.",
                ),
                strict=True,
            )
        ],
        "hard_limits": g.limits.model_dump(exclude_none=True),
        "assumptions": g.assumptions,
        "evidence_supplied": g.evidence,
        "unknowns": [
            "Physical fit and actuation",
            "Contact and jam calibration",
            "Correlated outages, power transients and environmental effects",
        ],
    }


def assemble(g, selected):
    parts = {}
    for key, (index, n) in zip(STAGES, selected, strict=True):
        part = getattr(g, key)[index]
        if not 1 <= n <= getattr(part, "max_lanes", 1):
            raise ValueError("Lane count outside design space")
        parts[key] = {"index": index, "lanes": n, **part.model_dump(exclude={"max_lanes"})}
    totals = {k: round(sum(p[k] * p["lanes"] for p in parts.values()), 8) for k in LIMITS[:3]}
    totals.update(
        length_mm=round(sum(p["size_mm"][0] for p in parts.values()) + 3 * g.gap_mm, 8),
        width_mm=round(
            max(p["size_mm"][1] * p["lanes"] + (p["lanes"] - 1) * g.gap_mm for p in parts.values()),
            8,
        ),
        height_mm=max(p["size_mm"][2] for p in parts.values()),
    )
    reject = [k for k, v in g.limits.model_dump(exclude_none=True).items() if totals[k] > v]
    m = g.mission
    cap = parts["storage"]["capacity"]
    if d := m.sphere_diameter_mm:
        box = parts["storage"]["size_mm"]
        if min(box) < d or math.prod(box) < cap * math.pi * d**3 / 6:
            reject.append("storage_geometry")
    if m.mode == "burst" and cap < m.preload:
        reject.append("preload")
    rates = {s: parts[s]["rate"] * parts[s]["lanes"] for s in SERVICE}
    supply = min(m.supply_per_s, rates["inlet"])
    # Optimistic bound without ramp, outages or contention.
    if m.mode == "cycle":
        stock = min(supply * m.collect_s, cap)
    elif m.mode == "burst":
        stock = m.preload
    else:
        stock = supply * m.deliver_s
    bound = min(stock, *(rates[s] * m.deliver_s for s in ("transfer", "outlet")))
    return {
        "id": "-".join(f"{i}{n}" for i, n in selected),
        "parts": parts,
        "totals": totals,
        "rejected": reject,
        "name": " · ".join(
            f"{p['lanes']}× {p['name']}" if p["lanes"] > 1 else p["name"] for p in parts.values()
        ),
        "ideal_per_s": round(bound * m.yield_fraction / m.duration, 6),
    }


def architectures(g):
    choices = [
        [
            (i, n)
            for i, p in enumerate(getattr(g, s))
            for n in range(1, getattr(p, "max_lanes", 1) + 1)
        ]
        for s in STAGES
    ]
    return [assemble(g, spec) for spec in itertools.product(*choices)]


def screen(rows):
    return {
        "generated": len(rows),
        "eligible": sum(not r["rejected"] for r in rows),
        "violations": dict(Counter(k for r in rows for k in r["rejected"])),
    }

"""Typed two-conductor branches with occurrence-local terminals and explicit pin mapping."""

import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .validation import Strict

Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Pin = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,19}$")]
Vec = Annotated[list[Annotated[float, Field(ge=-5000, le=5000)]], Field(min_length=3, max_length=3)]
Positive = Annotated[float, Field(gt=0, le=100000)]


class Terminal(Strict):
    occurrence: Key
    point_mm: Vec = Field(description="Center on the connector face in local part coordinates.")
    outward: Vec = Field(description="Local unit vector out of the connector.")
    supply_pin: Pin
    return_pin: Pin

    @model_validator(mode="after")
    def valid(self):
        if (
            not math.isclose(math.hypot(*self.outward), 1, abs_tol=1e-7)
            or self.supply_pin == self.return_pin
        ):
            raise ValueError("Give a unit direction and two distinct pins")
        return self


class BranchWire(Strict):
    start: Key
    end: Key
    pin_map: dict[Pin, Pin] = Field(
        min_length=2,
        max_length=2,
        description="Physical pin map from start to end. Compare with the required supply and return pins.",
    )
    via_mm: list[Vec] = Field(
        default_factory=list,
        max_length=12,
        description="Intermediate tangent intersections in assembly coordinates.",
    )
    bundle_od_mm: float = Field(gt=0, le=100)
    bend_radius_mm: float = Field(gt=0, le=1000)
    minimum_bend_mm: float = Field(gt=0, le=1000)
    slack_mm: float = Field(ge=0, le=10000)
    conductor_mohm_per_m: Positive
    contacts_loop_mohm: float = Field(ge=0, le=1e6)
    ampacity_a: Positive
    protection_a: Positive
    local_load_a: float = Field(ge=0, le=1e5)
    min_v: Positive

    @model_validator(mode="after")
    def bend(self):
        if self.bend_radius_mm <= self.bundle_od_mm / 2:
            raise ValueError("Bend radius must exceed bundle radius")
        return self


class HarnessTravel(Strict):
    moving: list[Key] = Field(min_length=1, max_length=12)
    kind: Literal["slide", "hinge"]
    axis: Vec
    pivot_mm: Vec | None = None
    travel: float = Field(
        ge=-3000, le=3000, description="Signed millimeters for slides or degrees for hinges."
    )

    @model_validator(mode="after")
    def motion(self):
        if (
            not math.isclose(math.hypot(*self.axis), 1, abs_tol=1e-7)
            or abs(self.travel) < 0.001
            or len(set(self.moving)) != len(self.moving)
        ):
            raise ValueError("Use a unit travel axis, nonzero travel and distinct occurrences")
        if (
            (self.kind == "hinge") != (self.pivot_mm is not None)
            or self.kind == "hinge"
            and abs(self.travel) > 360
        ):
            raise ValueError(
                "Only hinges require a pivot and their travel is limited to one revolution"
            )
        return self


class WiringPlan(Strict):
    source: Key
    source_v: Positive
    source_limit_a: Positive
    clearance_mm: float = Field(ge=0.01, le=100)
    terminals: dict[Key, Terminal] = Field(min_length=2, max_length=48)
    branches: dict[Key, BranchWire] = Field(min_length=1, max_length=24)
    travel: HarnessTravel | None = None

    @model_validator(mode="after")
    def network(self):
        used = set()
        edges = {}
        for route in self.branches.values():
            for k in (route.start, route.end):
                if k not in self.terminals or k in used:
                    raise ValueError("Every terminal must be defined and assigned exactly once")
                used.add(k)
            start = self.terminals[route.start].occurrence
            end = self.terminals[route.end].occurrence
            if start == end or end in edges or end == self.source:
                raise ValueError("Each downstream occurrence must have a single upstream feed")
            edges[end] = start
        if used != set(self.terminals):
            raise ValueError("Unwired terminal")
        for initial in edges:
            k = initial
            seen = set()
            while k != self.source:
                if k not in edges or k in seen:
                    raise ValueError("Every branch must lead back to the source")
                seen.add(k)
                k = edges[k]
        if self.travel and set(self.travel.moving) & (edges.keys() | {self.source}):
            raise ValueError(
                "Only stationary cable endpoints are supported during equipment travel"
            )
        return self

"""Engineering inputs to the imported conductor planner. Units are mm and degrees."""

from typing import Literal

from pydantic import Field, model_validator

from .assembly_edit import Instance, Vector
from .validation import Strict


class Terminal(Strict):
    name: Instance
    occurrence: Instance
    point_mm: Vector
    evidence: str = Field(min_length=1, max_length=180)
    exit_axis: Vector | None = None
    confirmed: bool = False

    @model_validator(mode="after")
    def direction(self):
        if not self.evidence.strip() or max(map(abs, self.point_mm)) > 1e6:
            raise ValueError("Use finite pin locations and supply evidence")
        if self.exit_axis is not None:
            check_axis(self.exit_axis)
        return self


def check_axis(axis):
    if not 1e-6 < max(map(abs, axis)) < 1e6:
        raise ValueError("Use a nonzero direction")


class Circuit(Strict):
    name: Instance
    pins: list[Instance] = Field(
        min_length=2, max_length=80, description="Physical terminal order along one net"
    )
    od_mm: float = Field(ge=0.5, le=20)
    evidence: str = Field(min_length=1, max_length=180)
    confirmed: bool = False
    extra_mm: float = Field(
        default=0,
        ge=0,
        le=1000,
        description="Extra length per span. Parallel transverse exits allow an automatic U-loop, otherwise an unmodeled reach allowance.",
    )


class Travel(Strict):
    name: Instance
    moving: list[Instance] = Field(min_length=1, max_length=128)
    kind: Literal["rotate", "slide"] = "rotate"
    axis: Vector
    pivot_mm: Vector
    lower: float = Field(ge=-2000, le=0)
    upper: float = Field(ge=0, le=2000)
    samples: int = Field(default=11, ge=3, le=41)
    basis: str = Field(min_length=1, max_length=280)

    @model_validator(mode="after")
    def validate_axis(self):
        check_axis(self.axis)
        if self.upper == self.lower or max(map(abs, self.pivot_mm)) > 1e6 or not self.basis.strip():
            raise ValueError("Provide distinct travel limits, pivot and evidence")
        return self


def validate_schedule(req):
    if req.action not in ("harness", "schematic") and (req.pins or req.nets or req.motions):
        raise ValueError("Use harness or schematic to evaluate pins, nets and motion")
    if req.networks and (req.pins or not req.include_can or req.action == "survey"):
        raise ValueError("Networks group automatic routes only, use ordered nets for explicit pins")
    for items in (req.pins, req.nets, req.motions, req.networks):
        if len({item.name for item in items}) != len(items):
            raise ValueError("Duplicate pin, net or motion name")
    if bool(req.pins) != bool(req.nets):
        raise ValueError("Supply both the terminals and their net assignments")
    available = {p.name for p in req.pins}
    used = set()
    for net in req.nets:
        if (
            set(net.pins) - available
            or len(set(net.pins)) != len(net.pins)
            or used.intersection(net.pins)
        ):
            raise ValueError("Unknown pin, duplicate terminal or terminal on multiple nets")
        if not net.evidence.strip():
            raise ValueError("Supply a source for the net")
        used.update(net.pins)
    if sum(len(n.pins) - 1 for n in req.nets) > 160:
        raise ValueError("Split the schedule at 160 conductors")
    if sum(m.samples + 1 for m in req.motions) > 180:
        raise ValueError("Split the requested motion study at 180 poses")
    return req


class Network(Strict):
    name: Instance
    groups: list[Instance] = Field(min_length=1, max_length=100)
    expected_nodes: int | None = Field(default=None, ge=1, le=500)
    evidence: str = Field(min_length=1, max_length=400)

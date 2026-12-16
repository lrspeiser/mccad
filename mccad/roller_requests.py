"""Inputs to the static-boundary transfer and guide search tools."""

import itertools
from typing import Annotated

from pydantic import Field, model_validator

from .assembly_edit import Handle, Instance, Vector
from .dynamic_studies import Compliance
from .experiments import experiment
from .roller_studies import Entry
from .validation import Strict
from .video import Label

Pair = Annotated[list[float], Field(min_length=2, max_length=2)]
Box = Annotated[list[Vector], Field(min_length=2, max_length=2)]


class AngledWheel(Strict):
    instance: Instance
    hub_mm: float = Field(
        gt=0,
        le=5000,
        description="Diameter of a coaxial cylindrical feature, used to find the installed axis",
    )
    ratio: float = Field(
        ge=-8,
        le=8,
        description="Signed speed ratio about the measured axis. Positive drives the +X shaft top toward +Y.",
    )
    free_axis: float = Field(
        default=0,
        ge=0,
        le=1,
        description="Fraction of tangential shaft-direction friction released by passive rollers",
    )


class DriveProgram(Strict):
    name: Label
    changes: list[Pair] = Field(
        min_length=1,
        max_length=12,
        description="Seconds after first passage and new speed multiplier, held until next change",
    )

    @model_validator(mode="after")
    def ordered(self):
        times = [x for x, _ in self.changes]
        if times != sorted(set(times)) or times[0] < 0 or any(abs(k) > 2 for _, k in self.changes):
            raise ValueError("Use increasing nonnegative times and multipliers within +/-2")
        return self


class Recovery(Strict):
    handle: Handle = Field(description="roller_survey result")
    reference_handle: Handle | None = Field(
        default=None,
        description="Optional roller_compare result with an observed interruption and the same survey",
    )
    track_handle: Handle | None = None
    gap_s: float | None = Field(default=None, gt=0, le=30)
    tolerance_s: float = Field(default=1, gt=0, le=5)
    origin_mm: Vector
    across: Vector
    forward: Vector
    wheels: list[AngledWheel] = Field(default_factory=list, max_length=16)
    boundaries: list[Instance] = Field(
        default_factory=list,
        max_length=48,
        description="Stationary STEP bodies for triangle contact",
    )
    region_mm: Box = Field(
        description="Local lower and upper center limits. Leaving the box counts as a loss."
    )
    queue_mm: Box = Field(
        description="Local box which must stay occupied between two accepted exits"
    )
    gate_mm: list[float] = Field(
        min_length=5,
        max_length=5,
        description="Local outlet x, downstream y, x half width, low z and high z",
    )
    material: Compliance | None = None
    material_handle: Handle | None = None
    drive_samples: list[Pair] = Field(
        default_factory=list,
        max_length=200,
        description="Optional [commanded, measured] line speeds in m/s to fit a common forward gain",
    )
    layouts: list[Entry] = Field(min_length=1, max_length=12)
    speeds_m_s: list[Annotated[float, Field(gt=0, le=4)]] = Field(min_length=1, max_length=8)
    programs: list[DriveProgram] = Field(default_factory=list, max_length=4)
    repeats: int = Field(default=5, ge=1, le=40)
    seed: int = Field(default=48967, ge=0, le=100000000)
    duration_s: float = Field(default=14, gt=0, le=40)
    deadline_s: float = Field(default=10, gt=0, le=40)
    step_ms: float = Field(default=1, ge=0.25, le=1.25)
    torque_nm: float = Field(default=0.7, gt=0, le=500)
    roller_mass_kg: float = Field(default=0.2, gt=0.001, le=80)

    @model_validator(mode="after")
    def check(self):
        if (
            (self.material is None) == (self.material_handle is None)
            or (self.gap_s is None) == (self.reference_handle is None)
            or self.track_handle
            and not self.reference_handle
        ):
            raise ValueError(
                "Supply one material source and either a target gap or a signed comparison"
            )
        if (
            self.deadline_s > self.duration_s
            or self.duration_s * 2000 / self.step_ms > 120000
            or any(p.changes[-1][0] >= self.duration_s for p in self.programs)
        ):
            raise ValueError("Check the deadline, program and solver horizon")
        for keys in [
            self.boundaries + [w.instance for w in self.wheels],
            ["Continuous"] + [p.name for p in self.programs],
            self.speeds_m_s,
            [x.name for x in self.layouts],
        ]:
            if len(set(keys)) != len(keys):
                raise ValueError("Use distinct bodies, speeds and names")
        if any(
            any(a >= b for a, b in zip(lo, hi, strict=True))
            for lo, hi in [self.region_mm, self.queue_mm]
        ):
            raise ValueError("Supply ordered local bounds")
        x, y, w, z, h = self.gate_mm
        lo, hi = self.region_mm
        if not (
            w > 0
            and lo[0] <= x - w < x + w <= hi[0]
            and lo[1] < y <= hi[1]
            and lo[2] <= z < h <= hi[2]
            and self.queue_mm[1][1] <= y
        ):
            raise ValueError("Keep the outlet inside the region and queue upstream")
        if self.drive_samples and (
            len(self.drive_samples) < 3
            or any(not (0 < a <= 8 and 0 < b <= 8) for a, b in self.drive_samples)
        ):
            raise ValueError("Supply at least three positive speed pairs up to 8 m/s")
        if (
            sum(len(x.centers_mm) for x in self.layouts)
            * len(self.speeds_m_s)
            * self.repeats
            * (1 + len(self.programs))
            * self.duration_s
            * 3000
            / self.step_ms
            > 190000000
        ):
            raise ValueError("Reduce recovery study size")
        return self


class Rail(Strict):
    stations_mm: list[Vector] = Field(
        min_length=2,
        max_length=12,
        description="Local [downstream y, min x, max x] at each station along a rail",
    )

    @model_validator(mode="after")
    def station_order(self):
        ys = [p[0] for p in self.stations_mm]
        if any(b - a < 0.1 for a, b in itertools.pairwise(ys)) or any(
            lo > hi or max(abs(y), abs(lo), abs(hi)) > 100000 for y, lo, hi in self.stations_mm
        ):
            raise ValueError("Use increasing stations and ordered finite widths")
        return self


class RailSearch(Strict):
    handle: Handle = Field(
        description="Signed roller_recovery result with baseline and common trials"
    )
    rails: list[Rail] = Field(min_length=1, max_length=3)
    bottom_mm: float = Field(ge=-100000, le=100000)
    height_mm: float = Field(ge=0.2, le=3000)
    thickness_mm: float = Field(ge=0.2, le=100)
    clearance_mm: float = Field(gt=0, le=50, default=1.0)
    candidates: int = Field(default=200, ge=3, le=400)
    finalists: int = Field(default=3, ge=1, le=6)
    validation_seed: int | None = Field(default=None, ge=0, le=200000000)
    loss_penalty: float = Field(
        default=1, ge=0, le=100, description="Exit-equivalent penalty per loss during search"
    )
    wheel_scales: list[Annotated[float, Field(ge=-2, le=2)]] = Field(
        default_factory=lambda: [1.0],
        min_length=1,
        max_length=4,
        description="Training only. Test changes to angled wheel speeds and signs, including nominal 1.",
    )
    training_blocks: int = Field(default=1, ge=1, le=5)
    search_s: float = Field(default=4, gt=0, le=20)
    seed: int = Field(default=10438, ge=0, le=100000000)
    validation_blocks: int = Field(default=6, ge=2, le=32)
    shifts_mm: list[float] = Field(
        default_factory=lambda: [0.0],
        min_length=1,
        max_length=5,
        description="Lateral installation offsets for fit and flow checks",
    )

    @model_validator(mode="after")
    def check(self):
        if (
            self.finalists > self.candidates
            or 1.0 not in self.wheel_scales
            or len(set(self.wheel_scales)) != len(self.wheel_scales)
            or 0 not in self.shifts_mm
            or len(set(self.shifts_mm)) != len(self.shifts_mm)
            or max(map(abs, self.shifts_mm)) > 300
        ):
            raise ValueError(
                "Include nominal wheel scale and position, distinct scales and shifts, and enough candidates"
            )
        return self


def roller_recovery(request: Recovery) -> dict[str, object]:
    """Run continuous and commanded recovery trials on a roller survey with angled wheels and installed mesh boundaries. Return measured and simulated films."""
    return experiment(request, "roller-recovery")


def roller_redesign(request: RailSearch) -> dict[str, object]:
    """Generate guide rails, check assembled CAD clearances and compare independent matched trials at two time steps. Return STEP, evidence and video."""
    return experiment(request, "roller-redesign")


class ResolutionStudy(Strict):
    handle: Handle = Field(description="Original signed roller_recovery result")
    design_handle: Handle | None = Field(
        default=None,
        description="Supply a related roller_redesign result to replay a held-out load",
    )
    index: int = Field(ge=0, le=100000, description="Zero-based release index in the study")
    candidate: Label | None = Field(
        default=None, description="Optional CAD-clear finalist. Defaults to the training leader."
    )


def roller_replay(request: ResolutionStudy) -> dict[str, object]:
    """Reproduce a signed continuous-drive trial across time steps. Optionally compare a verified guide under the identical starting conditions."""
    return experiment(request, "roller-replay")

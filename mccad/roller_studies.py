"""Measurements of roller surfaces and controlled transfer experiments on the resulting bank."""

from typing import Annotated

from pydantic import Field, model_validator

from .assembly_edit import Digest, Handle, Instance, Vector
from .experiments import experiment
from .validation import Strict
from .video import Label


class Roller(Strict):
    instance: Instance
    group: Label
    diameter_mm: float | None = Field(
        default=None,
        gt=0,
        le=5000,
        description="Optional prior to select an outside tread diameter within 0.05 mm",
    )
    min_land_mm: float = Field(default=2, gt=0, le=3000)
    ratio: float = Field(
        ge=-8,
        le=8,
        description="Surface velocity relative to commanded line speed. Positive moves the top toward local +Y.",
    )


class Survey(Strict):
    source: Digest
    rollers: list[Roller] = Field(min_length=1, max_length=48)
    diameter_mm: float = Field(
        gt=0, le=2000, description="Round product diameter to check against opposing surfaces"
    )

    @model_validator(mode="after")
    def validate_ids(self):
        if len({x.instance for x in self.rollers}) != len(self.rollers):
            raise ValueError("Use distinct roller occurrences")
        return self


class Entry(Strict):
    name: Label
    centers_mm: list[Vector] = Field(
        min_length=1, max_length=8, description="Initial sphere centers in assembly coordinates"
    )
    velocity_m_s: Vector
    jitter_mm: Vector = Field(default_factory=lambda: [0.0, 0.0, 0.0])

    @model_validator(mode="after")
    def bounds(self):
        if (
            max(map(abs, self.velocity_m_s)) > 6
            or min(self.jitter_mm) < 0
            or max(self.jitter_mm) > 100
        ):
            raise ValueError("Check release speeds and position tolerances")
        return self


class BankStudy(Strict):
    handle: Handle = Field(
        description="Signed transfer_3d study supplying the frozen outlines, product and event"
    )
    survey_handle: Handle
    track_handle: Handle | None = None
    replay_layout: Label | None = None
    origin_mm: Vector = Field(
        description="Assembly point mapped to the two-dimensional guide origin at the lower wall edge"
    )
    across: Vector = Field(
        description="Unit vector along the roller axes and incoming guide tangent"
    )
    forward: Vector = Field(
        description="Unit vector toward the outlet, perpendicular to across. Across cross forward is up."
    )
    layouts: list[Entry] = Field(min_length=1, max_length=12)
    speeds_m_s: list[Annotated[float, Field(gt=0, le=4)]] = Field(min_length=1, max_length=8)
    repeats: int = Field(default=6, ge=1, le=36)
    duration_s: float = Field(default=15, ge=1, le=40)
    deadline_s: float = Field(default=10, gt=0, le=40)
    step_ms: float = Field(default=1, ge=0.25, le=1.25)
    seed: int = Field(default=61423, ge=0, le=200000000)
    wall_shift_mm: list[float] = Field(
        default_factory=lambda: [0.0],
        min_length=1,
        max_length=8,
        description="Longitudinal installation offsets of both guide walls relative to fixed shafts and exit",
    )
    torque_nm: float = Field(default=0.7, gt=0, le=500)
    roller_mass_kg: float = Field(default=0.2, gt=0.001, le=80)

    @model_validator(mode="after")
    def budget(self):
        if (
            (self.replay_layout is None) != (self.track_handle is None)
            or self.replay_layout is not None
            and self.replay_layout not in {x.name for x in self.layouts}
        ):
            raise ValueError(
                "Pick a declared layout and supply its original track handle for the event video"
            )
        if self.deadline_s > self.duration_s or self.duration_s * 2000 / self.step_ms > 120000:
            raise ValueError("Check deadline and integration step count")
        if (
            len({e.name for e in self.layouts}) != len(self.layouts)
            or len(set(self.speeds_m_s)) != len(self.speeds_m_s)
            or len(set(self.wall_shift_mm)) != len(self.wall_shift_mm)
        ):
            raise ValueError("Use distinct load names, commands and offsets")
        if 0 not in self.wall_shift_mm or max(map(abs, self.wall_shift_mm)) > 300:
            raise ValueError("Include the zero offset and keep shifts within 300 mm")
        budget = (
            sum(len(e.centers_mm) for e in self.layouts)
            * self.repeats
            * len(self.speeds_m_s)
            * (3 * len(self.wall_shift_mm) + 1)
            * self.duration_s
            * 3000
            / self.step_ms
        )
        if budget > 235000000:
            raise ValueError("Reduce load count, shifts or simulation time")
        return self


def roller_survey(request: Survey) -> dict[str, object]:
    """Measure external cylindrical contact lands, axis lines, spans and opposing gaps on installed CAD. Return STEP witnesses, CSV and a video."""
    return experiment(request, "roller-survey")


def roller_compare(request: BankStudy) -> dict[str, object]:
    """Replace the generic drive with measured parallel rollers. Inspect guide interference and compare all alternatives with a bare roller control."""
    return experiment(request, "roller-compare")

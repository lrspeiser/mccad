"""Persist the typed design brief alongside a generated, editable frame."""

from typing import Literal

from pydantic import Field, model_validator

from .validation import Strict


class Payload(Strict):
    width_mm: float = Field(ge=180, le=260, multiple_of=1)
    depth_mm: float = Field(ge=100, le=210, multiple_of=1)
    height_mm: float = Field(ge=30, le=250, multiple_of=1)
    mass_kg: float = Field(ge=0.5, le=12)
    max_top_mm: float = Field(default=550, ge=250, le=700)
    max_sag_mm: float = Field(default=1, gt=0, le=4)
    vertical_g: float = Field(default=2, ge=1, le=4)
    lateral_g: float = Field(default=1, ge=0.25, le=3)


class SwerveInputs(Strict):
    kind: Literal["swerve_base.v1", "swerve_robot.v1"]
    width_in: float = Field(default=27, ge=24, le=34, multiple_of=0.125)
    depth_in: float = Field(default=27, ge=24, le=34, multiple_of=0.125)
    max_mass_g: float = Field(
        default=5000,
        gt=0,
        le=100000,
        description="Modeled solids including any installed equipment envelopes. Excludes the four purchased modules.",
    )
    rail_point_load_n: float = Field(
        default=500,
        gt=0,
        le=10000,
        description="Separate midspan load on the longest simply supported rail",
    )
    max_sag_mm: float = Field(default=0.45, gt=0, le=10)
    max_bend_mpa: float = Field(default=60, gt=0, le=300)
    module_lateral_n: float = Field(
        default=300,
        gt=0,
        le=5000,
        description="In-plane load at steering axis in the interface plane",
    )
    max_single_wall_bearing_mpa: float = Field(default=50, gt=0, le=300)
    max_shank_shear_mpa: float = Field(default=50, gt=0, le=300)
    outfit: bool = Field(
        default=False,
        exclude_if=lambda x: not x,
        description="Add a removable belly pan, battery restraints, Systemcore control layout, bumpers and wiring schedule. Set a fitted mass budget, e.g. 32000 g, excluding WCP modules.",
    )
    battery_offset_y_mm: float = Field(
        default=0,
        ge=-20,
        le=20,
        multiple_of=0.001,
        exclude_if=lambda v: not v,
        description="Signed cradle center from the chassis origin on Y. Low-profile outfit only. Rechecks hardware, restraint and clearances.",
    )
    low_profile: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description="For a fitted swerve_base.v1, turn the nominal battery on its side and shorten the radio and breaker posts. Requires battery orientation and access review.",
    )
    module: Literal["x2", "x2i"] = Field(
        default="x2",
        exclude_if=lambda value: value == "x2",
        description="WCP X2 standard or X2i inverted with Kraken X60, tube mount.",
    )
    include_vendor_step: bool = Field(
        default=False,
        description="Use the server's pinned WCP module STEP for detailed drivetrain and fit artifacts.",
    )
    payload: Payload | None = Field(default=None, exclude_if=lambda value: value is None)
    min_width_in: float | None = Field(
        default=None, ge=26, le=29, multiple_of=0.5, exclude_if=lambda value: value is None
    )
    min_depth_in: float | None = Field(
        default=None, ge=26, le=29, multiple_of=0.5, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def robot_defaults(cls, values):
        if isinstance(values, dict) and values.get("kind") == "swerve_robot.v1":
            return {"outfit": True, "max_mass_g": 32000, **values}
        return values

    @model_validator(mode="after")
    def platform_scope(self):
        if self.battery_offset_y_mm and not self.low_profile:
            raise ValueError("Battery shift requires the low-profile fitted base")
        if self.low_profile and (not self.outfit or self.kind != "swerve_base.v1"):
            raise ValueError("low_profile requires swerve_base.v1 with outfit=true")
        if self.kind == "swerve_robot.v1":
            if self.payload is None or not self.outfit:
                raise ValueError("a swerve robot requires a payload brief and a fitted base")
            if (self.min_width_in or 26) > self.width_in or (
                self.min_depth_in or 26
            ) > self.depth_in:
                raise ValueError(
                    "robot frame bounds must include a footprint of at least 26 in per side"
                )
        elif (
            self.payload is not None
            or self.min_width_in is not None
            or self.min_depth_in is not None
        ):
            raise ValueError("use swerve_robot.v1 for a payload platform or footprint range")
        return self

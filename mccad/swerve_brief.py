"""Persist the typed design brief alongside a generated, editable frame."""

from typing import Literal

from pydantic import Field

from .validation import Strict


class SwerveInputs(Strict):
    kind: Literal["swerve_base.v1"]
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
    include_vendor_step: bool = Field(
        default=False,
        description="Use the server's pinned WCP-1701 to add drivetrain.step and vendor-fit.json. Install with python -m mccad.wcp first.",
    )

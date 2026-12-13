"""Find a small passive housing and divider for the reference PCB."""

from itertools import product
from typing import Literal

from pydantic import Field, model_validator

from .enclosure import Enclosure, estimates
from .requirements import Candidate, Check, Requirement
from .study import DIVIDERS
from .validation import Strict


class BoardDuty(Strict):
    ambient_c: float = Field(ge=-20, le=60)
    heat_w: float = Field(ge=0, le=20, description="Heat in addition to divider dissipation")
    min_film_w_m2k: float = Field(ge=1, le=100)
    max_surface_c: float = Field(ge=0, le=120)
    min_nominal_sense_v: float = Field(ge=0, le=3.3)
    max_nominal_sense_v: float = Field(ge=0, le=3.3)

    @model_validator(mode="after")
    def ordered(self):
        if self.max_nominal_sense_v < self.min_nominal_sense_v:
            raise ValueError("empty nominal sense voltage range")
        return self

    def limits(self, voltage, surface):
        return [
            Check("sense_v", voltage, self.min_nominal_sense_v, True),
            Check("sense_v", voltage, self.max_nominal_sense_v),
            Check("surface_c", surface, self.max_surface_c),
        ]

    def options(self, material, port_x_mm=30):
        for width, depth, height, wall, divider in product(
            (84, 88, 92, 96, 108, 120),
            (52, 54, 56, 58, 64, 72, 80),
            range(18, 37, 2),
            (1.5, 2, 2.5, 3),
            DIVIDERS,
        ):
            yield Enclosure(
                width_mm=width,
                depth_mm=depth,
                height_mm=height,
                wall_mm=wall,
                material=material,
                port_x_mm=port_x_mm,
                divider=divider,
                ambient_c=self.ambient_c,
                auxiliary_heat_w=self.heat_w,
                film_w_m2k=self.min_film_w_m2k,
                max_surface_c=self.max_surface_c,
            )


class Housing(Requirement, BoardDuty):
    kind: Literal["house_reference_board.v1"]
    max_width_mm: float = Field(default=120, gt=0)
    max_depth_mm: float = Field(default=82, gt=0)
    max_height_mm: float = Field(default=40, gt=0)
    material: Literal["polymer", "aluminum"] = "polymer"

    objectives = ("mass_g", "surface_c")
    requires_spice = True
    limitations = (
        "Fixed 60 x 40 mm reference board, proxy components and unthreaded screws.",
        "Uniform external convection and nominal DC only. No hot spot or tolerance prediction.",
        "Board layout requires electrical and manufacturing review. No watertightness rating.",
    )

    def candidates(self):
        for s in self.options(self.material):
            width, depth, height = s.width_mm, s.depth_mm, s.height_mm
            m = estimates(s)
            yield Candidate(
                s.model_dump(),
                [
                    Check("width_mm", width, self.max_width_mm),
                    Check("depth_including_connector_mm", depth + 2, self.max_depth_mm),
                    Check("height_including_heads_mm", height + 3.6, self.max_height_mm),
                    Check("mass_g", m["mass_g"], self.max_mass_g),
                    *self.limits(m["sense_v"], m["surface_c"]),
                ],
                (m["mass_g"], m["surface_c"]),
            )

    def source(self, trial):
        return Enclosure.model_validate(trial.parameters)

    def verify(self, root, trial, built):
        spice = built["spice"]
        return self.limits(spice["sense_v"], spice["surface_c"])

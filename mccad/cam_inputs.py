"""Typed machining setup for flat-end tools and three orthogonal machine axes."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from .assembly_edit import Handle, Instance
from .cad_evidence import CADSource
from .project_intent import Label, Name
from .release import SIGNATURE
from .revisions import Project
from .validation import Strict

POST = "linuxcnc_3axis.v1"


def on_grid(value):
    normalized = round(value, 3)
    if abs(value - normalized) > 1e-9:
        raise ValueError("Use a 0.001 mm grid")
    return normalized


Coordinate = Annotated[float, Field(ge=-5000, le=5000), AfterValidator(on_grid)]
PositiveMM = Annotated[float, Field(ge=0.001, le=1000), AfterValidator(on_grid)]
Vector = Annotated[list[Coordinate], Field(min_length=3, max_length=3)]
XY = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]
Rate = Annotated[int, Field(ge=1, le=50000)]


class Limits(Strict):
    min_mm: Vector
    max_mm: Vector

    @model_validator(mode="after")
    def increasing(self):
        if any(lo >= hi for lo, hi in zip(self.min_mm, self.max_mm, strict=True)):
            raise ValueError("Each lower limit must be below its upper limit")
        return self


class Stock(Limits):
    material: Label


class Workholding(Limits):
    id: Name


class MillingMachine(Strict):
    id: Project
    configuration: Label
    travel: Limits
    g54_machine_mm: Vector
    max_spindle_rpm: Rate
    max_cut_mm_min: Rate
    max_plunge_mm_min: Rate
    postprocessor: Literal["linuxcnc_3axis.v1"] = POST


class FlatEndMill(Strict):
    number: int = Field(ge=1, le=999)
    center_cutting: Literal[True]
    diameter_mm: PositiveMM
    flute_length_mm: PositiveMM
    shank_diameter_mm: PositiveMM
    stickout_mm: PositiveMM
    holder_diameter_mm: PositiveMM
    holder_length_mm: PositiveMM
    tool_table_z_mm: PositiveMM
    max_rpm: Rate
    max_cut_mm_min: Rate
    max_plunge_mm_min: Rate
    runout_mm: Annotated[float, Field(ge=0, le=0.1), AfterValidator(on_grid)]

    @model_validator(mode="after")
    def tool_stack(self):
        if self.flute_length_mm > self.stickout_mm:
            raise ValueError("Flutes must end at or below the holder")
        if self.tool_table_z_mm < self.stickout_mm + self.holder_length_mm:
            raise ValueError("The holder and stickout must fit below the tool-table gauge line")
        if self.runout_mm >= self.diameter_mm / 4:
            raise ValueError("Runout is too large for the declared cutter")
        return self


class Cut(Strict):
    id: Name
    bottom_z_mm: Coordinate
    stepdown_mm: PositiveMM


class PlungeBore(Cut):
    kind: Literal["plunge_bore"]
    center_mm: XY


class RectangularPocket(Cut):
    kind: Literal["rectangular_pocket"]
    min_mm: XY
    max_mm: XY
    stepover_mm: PositiveMM


Operation = Annotated[PlungeBore | RectangularPocket, Field(discriminator="kind")]


class CamSetup(Strict):
    project: Project
    source: CADSource
    part: Instance
    part_offset_mm: Vector = Field(default_factory=lambda: [0, 0, 0])
    machine: MillingMachine
    stock: Stock
    fixtures: list[Workholding] = Field(min_length=1, max_length=16)
    fixture_clearance_mm: PositiveMM = 0.2
    tool: FlatEndMill
    start_mm: Vector
    safety_height_mm: Coordinate
    spindle_rpm: Rate
    spinup_seconds: int = Field(ge=1, le=30)
    feed_mm_min: Rate
    plunge_mm_min: Rate
    operations: list[Operation] = Field(min_length=1, max_length=24)
    max_residual_mm3: float = Field(ge=0.00001, le=10000)
    max_gouge_mm3: float = Field(ge=0.00001, le=10000)

    @model_validator(mode="after")
    def machining_inputs(self):
        if self.source.kind == "native" and self.source.project != self.project:
            raise ValueError("The CAM setup and CAD revision must use the same project")
        if len({row.id for row in self.operations}) != len(self.operations):
            raise ValueError("Use distinct operation IDs")
        if len({row.id for row in self.fixtures}) != len(self.fixtures):
            raise ValueError("Use distinct workholding IDs")
        if (
            self.start_mm[2] != self.safety_height_mm
            or self.safety_height_mm <= self.stock.max_mm[2]
        ):
            raise ValueError("The start position and safety height must be above the stock")
        if (
            self.spindle_rpm > min(self.tool.max_rpm, self.machine.max_spindle_rpm)
            or self.feed_mm_min > min(self.tool.max_cut_mm_min, self.machine.max_cut_mm_min)
            or self.plunge_mm_min > min(self.tool.max_plunge_mm_min, self.machine.max_plunge_mm_min)
        ):
            raise ValueError(
                "Feeds and spindle speed must stay within the tool and machine ratings"
            )
        for operation in self.operations:
            if operation.bottom_z_mm >= self.stock.max_mm[2]:
                raise ValueError(f"Cut {operation.id} must finish below the stock top")
            if operation.stepdown_mm > self.tool.flute_length_mm:
                raise ValueError(f"Cut {operation.id} exceeds the available flute length per step")
            if isinstance(operation, RectangularPocket):
                if any(
                    high - low <= self.tool.diameter_mm
                    for low, high in zip(operation.min_mm, operation.max_mm, strict=True)
                ):
                    raise ValueError(f"Pocket {operation.id} needs room for the cutter radius")
                if operation.stepover_mm > self.tool.diameter_mm - 2 * self.tool.runout_mm:
                    raise ValueError(f"Pocket {operation.id} has uncovered raster passes")
        return self


class SimulateCAM(Strict):
    setup: Handle


class PostCAM(Strict):
    simulation: Handle
    reviewer: Name
    signature: SIGNATURE

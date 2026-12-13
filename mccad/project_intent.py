"""Portable design intent recorded alongside a native revision."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .material_data import MaterialPlan
from .sourcing_inputs import Procurement
from .validation import Strict

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Label = Annotated[str, Field(min_length=1, max_length=120)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]


class Quantity(Strict):
    value: float = Field(ge=-1e12, le=1e12)
    unit: Literal["mm", "in", "m", "g", "kg", "N", "MPa", "deg", "W", "V", "A", "s", "count"]


class Requirement(Strict):
    description: Text
    comparison: Literal["at_least", "at_most", "equal"] | None = None
    target: Quantity | None = None
    priority: Literal["required", "preferred"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    tolerance: Quantity | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def quantitative(self):
        if (self.comparison is None) != (self.target is None):
            raise ValueError("a quantitative requirement needs both a comparison and a target")
        if self.tolerance is not None and (
            self.comparison != "equal"
            or self.target is None
            or self.tolerance.unit != self.target.unit
            or self.tolerance.value < 0
        ):
            raise ValueError("a symmetric tolerance needs an equal target in the same units")
        return self


class Interface(Strict):
    description: Text
    frame: Name | None = None
    point_mm: list[Annotated[float, Field(ge=-5000, le=5000)]] = Field(min_length=3, max_length=3)


class ProjectIntent(Strict):
    title: Label | None = None
    intent: Text | None = None
    display_unit: Literal["mm", "in"] = "mm"
    requirements: dict[Name, Requirement] = Field(default_factory=dict, max_length=64)
    interfaces: dict[Name, Interface] = Field(default_factory=dict, max_length=32)
    properties: dict[Name, Label] = Field(default_factory=dict, max_length=64)
    parameters: dict[Name, Quantity] = Field(
        default_factory=dict, max_length=64, exclude_if=lambda value: not value
    )
    procurement: Procurement | None = Field(default=None, exclude_if=lambda value: value is None)
    materials: MaterialPlan | None = Field(default=None, exclude_if=lambda value: value is None)

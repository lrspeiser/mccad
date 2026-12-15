"""Portable design intent recorded alongside a native revision."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .design_checks import DesignChecks
from .material_data import MaterialPlan
from .sourcing_inputs import Procurement
from .validation import Strict

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Label = Annotated[str, Field(min_length=1, max_length=120)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
ContentDigest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Quantity(Strict):
    value: float = Field(ge=-1e12, le=1e12)
    unit: Literal[
        "mm", "in", "m", "g", "kg", "N", "MPa", "deg", "W", "V", "A", "s", "count", "ratio"
    ]

    @property
    def family(self):
        return {"in": "mm", "m": "mm", "kg": "g"}.get(self.unit, self.unit)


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


class ParameterBinding(Strict):
    parameter: Name
    op: Literal["sketch.dimension", "feature.dimension"]
    feature: Name
    dimension: Name
    section: int | None = Field(default=None, ge=1, le=12, exclude_if=lambda value: value is None)

    @property
    def target(self):
        return self.op, self.feature, self.dimension, self.section


class Configuration(Strict):
    overrides: dict[Name, Quantity] = Field(default_factory=dict, max_length=64)


class ElectronicsRevision(Strict):
    board_sha256: ContentDigest
    schematic_sha256: ContentDigest | None
    connector: Label
    inputs_sha256: ContentDigest


class ProjectIntent(Strict):
    design_checks: DesignChecks | None = Field(
        default=None,
        exclude_if=lambda x: x is None,
        description="Persistent CAD requirements. Rechecked on every native preview and build. A complete replacement changes the project specification.",
    )
    title: Label | None = None
    intent: Text | None = None
    display_unit: Literal["mm", "in"] = "mm"
    requirements: dict[Name, Requirement] = Field(default_factory=dict, max_length=64)
    interfaces: dict[Name, Interface] = Field(default_factory=dict, max_length=32)
    properties: dict[Name, Label] = Field(default_factory=dict, max_length=64)
    parameters: dict[Name, Quantity] = Field(
        default_factory=dict, max_length=64, exclude_if=lambda value: not value
    )
    parameter_bindings: dict[Name, ParameterBinding] = Field(
        default_factory=dict, max_length=128, exclude_if=lambda value: not value
    )
    configurations: dict[Name, Configuration] = Field(
        default_factory=dict, max_length=64, exclude_if=lambda value: not value
    )
    active_configuration: Name | None = Field(default=None, exclude_if=lambda value: value is None)
    procurement: Procurement | None = Field(default=None, exclude_if=lambda value: value is None)
    materials: MaterialPlan | None = Field(default=None, exclude_if=lambda value: value is None)
    electronics: ElectronicsRevision | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def parameter_references(self):
        if (
            self.active_configuration is not None
            and self.active_configuration not in self.configurations
        ):
            raise ValueError(f"UNKNOWN_CONFIGURATION: {self.active_configuration}")
        targets = set()
        for name, binding in self.parameter_bindings.items():
            if binding.parameter not in self.parameters:
                raise ValueError(f"UNKNOWN_PARAMETER: {name} refers to {binding.parameter}")
            if binding.section is not None and binding.op == "sketch.dimension":
                raise ValueError(f"PARAMETER_SECTION: {name} must select a feature dimension")
            if binding.target in targets:
                raise ValueError(
                    f"DUPLICATE_PARAMETER_TARGET: {name} drives an already bound dimension"
                )
            targets.add(binding.target)
        for name, configuration in self.configurations.items():
            for parameter, override in configuration.overrides.items():
                baseline = self.parameters.get(parameter)
                if baseline is None:
                    raise ValueError(f"UNKNOWN_PARAMETER: {name} overrides {parameter}")
                if baseline.family != override.family:
                    raise ValueError(
                        f"CONFIGURATION_UNIT: {name} must use a compatible unit for {parameter}"
                    )
        return self

    def effective_parameters(self):
        if self.active_configuration is None:
            return self.parameters
        return self.parameters | self.configurations[self.active_configuration].overrides

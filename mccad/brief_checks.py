"""Typed acceptance criteria and deterministic review of chat-generated CAD."""

import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import worker
from .engineering import EngineeringLimit
from .material_data import MaterialID
from .packages import save
from .validation import Strict

Label = Annotated[str, Field(min_length=1, max_length=160)]
Point = Annotated[list[float], Field(min_length=3, max_length=3)]
Status = Literal["passed", "failed", "unverified"]


class Range(Strict):
    minimum: float
    maximum: float

    @model_validator(mode="after")
    def ordered(self):
        if self.minimum > self.maximum:
            raise ValueError("The expected minimum exceeds the maximum")
        return self


class Bounds(Strict):
    minimum: float | None = Field(default=None, exclude_if=lambda v: v is None)
    maximum: float | None = Field(default=None, exclude_if=lambda v: v is None)
    source: Label | None = Field(default=None, exclude_if=lambda v: v is None)
    basis: Literal["requirement", "target"] = Field(
        default="requirement", exclude_if=lambda v: v == "requirement"
    )

    @model_validator(mode="after")
    def ordered(self):
        if self.minimum is None and self.maximum is None:
            raise ValueError("Specify a minimum or maximum")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("The expected minimum exceeds the maximum")
        return self


class Fixture(Strict):
    kind: Literal["fixture"]
    label: Label
    occurrence: Label
    axis: Literal["x", "y", "z"]
    side: Literal["min", "max"]
    nominal: Label
    source: Label

    def mm(self):
        from .dimensions_input import millimeters

        return millimeters(self.nominal)

    @model_validator(mode="after")
    def verify_units(self):
        self.mm()
        return self


class Span(Bounds):
    datum: Label | None = Field(
        default=None,
        description="Required product occurrence touching the low side of this span",
        exclude_if=lambda v: v is None,
    )
    pose: Label | None = Field(default=None, exclude_if=lambda v: v is None)
    kind: Literal["span"]
    label: Label
    axis: Literal["x", "y", "z"]


class Mass(Bounds):
    kind: Literal["mass"]
    label: Label


class Region(Range):
    kind: Literal["region"]
    label: Label
    origin_mm: Point
    size_mm: Point

    @model_validator(mode="after")
    def valid_region(self):
        if not all(0.001 <= size <= 10_000 for size in self.size_mm):
            raise ValueError("A probe must have positive dimensions between 0.001 and 10000 mm")
        if not all(abs(value) <= 10_000 for value in self.origin_mm):
            raise ValueError("A probe origin must be within 10000 mm")
        if not 0 <= self.minimum <= self.maximum <= 1:
            raise ValueError("Probe limits must be solid volume fractions between zero and one")
        return self


class ThroughBore(Range):
    kind: Literal["through_bore"]
    label: Label
    axis: Literal["x", "y", "z"] = "z"
    center_mm: Annotated[list[float], Field(min_length=2, max_length=2)]
    position_tolerance_mm: float = Field(default=0.1, gt=0, le=10)


class OccurrenceGap(Range):
    kind: Literal["occurrence_gap"]
    label: Label
    first: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
    second: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]

    @model_validator(mode="after")
    def pair(self):
        if self.first == self.second or self.minimum < 0:
            raise ValueError("Specify distinct occurrences and a nonnegative gap in mm")
        return self


class MaterialAssignment(Strict):
    kind: Literal["material"]
    label: Label
    part: MaterialID
    material: MaterialID


class ExternalEvidence(Strict):
    kind: Literal["external"]
    label: Label
    needed: Label


Check = Annotated[
    Span
    | Fixture
    | Mass
    | OccurrenceGap
    | Region
    | ThroughBore
    | MaterialAssignment
    | EngineeringLimit
    | ExternalEvidence,
    Field(discriminator="kind"),
]


class Contract(Strict):
    checks: list[Check] = Field(min_length=1, max_length=24)


class Scope(Strict):
    wallplate_hook: bool = False
    pla: bool = False
    coat: bool = False


def scope_for(user_messages):
    """Recognize explicit wallplate/hanger requirements independently of model output."""
    text = "\n".join(user_messages).lower()
    wallplate = re.search(
        r"\b(?:light[\s-]*switch|switch[\s-]*(?:cover|plate)|wall[\s-]*plate)\b", text
    )
    hanger = re.search(r"\b(?:coat|clothes|hang(?:er|ing)|hook)s?\b", text)
    return Scope(
        wallplate_hook=bool(wallplate and hanger),
        pla=bool(re.search(r"\bpla\b", text)),
        coat=bool(re.search(r"\bcoats?\b", text)),
    )


class Evidence(Strict):
    label: str
    status: Status
    detail: str


def evidence(label, status, detail):
    return Evidence(label=label, status=status, detail=detail).model_dump()


def report(checks, step_sha256=None):
    statuses = {check["status"] for check in checks}
    return {
        "version": "brief-checks.v1",
        "status": "failed"
        if "failed" in statuses
        else ("unverified" if "unverified" in statuses else "passed"),
        "checks": checks,
        "step_sha256": step_sha256,
    }


def review(
    root, scope: Scope, contract: Contract | None, step_name="assembly.step", *, wireframe=False
):
    if not (root / step_name).is_file():
        return report([evidence("Solid geometry", "failed", "No STEP solid was produced.")])
    save(
        root,
        "brief-check-plan.json",
        {
            "scope": scope.model_dump(),
            "contract": contract.model_dump() if contract else None,
            "step_name": step_name,
            "wireframe": wireframe,
        },
    )
    try:
        worker("brief_worker", root)
    except RuntimeError:
        return report(
            [
                evidence(
                    "CAD requirement verification",
                    "unverified",
                    "The exact STEP verification did not complete.",
                )
            ]
        )
    return json.loads((root / "brief-checks.json").read_text())


def read_turn(path: Path):
    scope_path = path / "brief-scope.json"
    if not scope_path.is_file():
        return None
    scope = Scope.model_validate_json(scope_path.read_bytes())
    checks_path = path / "brief-contract.json"
    contract = (
        Contract.model_validate_json(checks_path.read_bytes()) if checks_path.is_file() else None
    )
    return scope, contract

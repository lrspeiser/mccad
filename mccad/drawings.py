"""Plan drawing sheets and publish their revision-bound PDF and section files."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Instance
from .cad_evidence import CADSource, pin_cad
from .opening_checks import OpeningCheck, validate_pattern
from .packages import publish, publish_files, save
from .revisions import Sha
from .validation import Strict

Axis = Literal["x", "y", "z"]
Line = Annotated[str, Field(min_length=1, max_length=104, pattern=r"^[ -~]+$")]


class DrawingSpan(Strict):
    axis: Axis
    nominal_mm: float = Field(gt=0, le=20000)
    tolerance_mm: float = Field(ge=0, le=100)


class DrawingSection(Strict):
    axis: Axis
    at_mm: float = Field(ge=-10000, le=10000)
    dxf: bool = False


class DrawingSheet(Strict):
    target: Literal["assembly", "part"]
    part: Instance | None = None
    title: Line | None = None
    hidden_lines: bool = True
    checks: list[DrawingSpan] = Field(default_factory=list, max_length=3)
    opening_checks: list[OpeningCheck] = Field(
        default_factory=list,
        max_length=128,
        description="Optional complete pattern of circular top openings in part-local XY. Empty means unchecked.",
    )
    section: DrawingSection | None = None
    notes: list[Line] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def target_is_complete(self):
        if (self.target == "part") != (self.part is not None):
            raise ValueError("Give a part ID only for a part sheet")
        if self.section and self.section.dxf and self.target != "part":
            raise ValueError("Choose a part sheet for a closed section DXF")
        if len({item.axis for item in self.checks}) != len(self.checks):
            raise ValueError("Specify each span check once")
        if self.opening_checks and self.target != "part":
            raise ValueError("Check a hole pattern on a part sheet")
        validate_pattern(self.opening_checks)
        return self


class Drawings(Strict):
    source: CADSource
    sheets: list[DrawingSheet] = Field(min_length=1, max_length=16)
    planned_sha256: Sha | None = None


def drawing_run(request: Drawings, generate):
    pinned = pin_cad(request.source)
    for sheet in request.sheets:
        if sheet.part is not None and sheet.part not in pinned.parts:
            raise ValueError(f"Unknown drawing part or occurrence: {sheet.part}")
        if sheet.target == "assembly" and len(pinned.occurrences) > 256:
            raise ValueError("Select a part sheet for an assembly with more than 256 occurrences")

    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as directory:
        root = Path(directory)
        built = pinned.stage(root, viewer=generate)
        report = stage_drawings(root, pinned, request, built, generate)
        if not generate:
            return report
        return publish(root, pinned.record, built) if pinned.record else publish_files(root, built)


def stage_drawings(root, pinned, request, built, generate):
    retained = (
        (pinned.record or {}).get("metadata", {}).get("design_checks", {}).get("opening_checks", {})
    )
    if retained:
        request = request.model_copy(deep=True)
        for sheet in request.sheets:
            if sheet.part in retained:
                if (
                    sheet.opening_checks
                    and [c.model_dump() for c in sheet.opening_checks] != retained[sheet.part]
                ):
                    raise ValueError("Mating requirements differ from the saved design checks")
                sheet.opening_checks = [
                    OpeningCheck.model_validate(c) for c in retained[sheet.part]
                ]
    save(
        root,
        "drawing-request.json",
        {
            "pin": pinned.pin,
            "sheets": [sheet.model_dump() for sheet in request.sheets],
            "render": generate,
            "planned_sha256": request.planned_sha256,
        },
    )
    worker("drawing_geometry", root)
    report = json.loads((root / "drawing-report.json").read_text())
    if report.get("diagnostic"):
        raise ValueError(report["diagnostic"])
    summary = {
        "plan_sha256": report["plan_sha256"],
        "sheets": len(report["sheets"]),
        "opening_checks_passed": report["opening_checks_passed"],
        "pages": report["pages"],
        "span_checks_passed": report["span_checks_passed"],
        "drawing_status": "review_only",
    }
    if not generate:
        return report
    if summary["opening_checks_passed"] is False:
        built["warnings"].append("DRAWING_OPENING_MISMATCH")
    if not summary["span_checks_passed"]:
        built["warnings"].append("DRAWING_SPAN_MISMATCH")
    built.update(drawings=summary, status="drawing_review")
    return report


def plan_drawing(request: Drawings):
    return drawing_run(request, generate=False)


def generate_drawing(request: Drawings):
    return drawing_run(request, generate=True)

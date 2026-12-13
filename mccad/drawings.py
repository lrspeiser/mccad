"""Plan drawing sheets and publish their revision-bound PDF and section files."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Handle, Instance, revision
from .packages import (
    build_record,
    publish,
    publish_files,
    save,
    sha,
    verified_manifest,
    verified_record,
)
from .revisions import Read, Sha
from .validation import Strict

Axis = Literal["x", "y", "z"]
Line = Annotated[str, Field(min_length=1, max_length=104, pattern=r"^[ -~]+$")]


class NativeDrawingSource(Read):
    kind: Literal["native"]
    revision: Sha


class ExchangeDrawingSource(Strict):
    kind: Literal["exchange"]
    handle: Handle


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
        return self


class Drawings(Strict):
    source: Annotated[NativeDrawingSource | ExchangeDrawingSource, Field(discriminator="kind")]
    sheets: list[DrawingSheet] = Field(min_length=1, max_length=16)
    planned_sha256: Sha | None = None


def signed_copy(source, manifest, name, destination):
    expected = manifest["sha256"].get(name)
    if not expected:
        raise ValueError(f"Drawing source does not contain {name}")
    captured = destination / name
    shutil.copyfile(source / name, captured)
    if sha(captured) != expected:
        raise ValueError(f"Drawing source digest changed: {name}")
    return expected


def drawing_run(request: Drawings, generate):
    source = request.source
    record = None
    if isinstance(source, NativeDrawingSource):
        record = verified_record(source)
        part_ids = record["plan"]["model"]["parts"]
        pin = {
            "kind": source.kind,
            "project": source.project,
            "branch": source.branch,
            "revision": record["revision"],
            "model_sha256": record["model_sha256"],
        }
        estimates = len(record["plan"]["model"]["occurrences"])
    else:
        _, tree = revision(source.handle)
        original, manifest, _, _ = verified_manifest(source.handle)
        part_ids = {row["id"] for row in tree["instances"]}
        pin = {
            "kind": source.kind,
            "source_sha256": tree["source"],
            "run": manifest["run"],
            "step_sha256": manifest["sha256"].get("assembly.step"),
        }
        estimates = len(tree["instances"])
    for sheet in request.sheets:
        if sheet.part is not None and sheet.part not in part_ids:
            raise ValueError(f"Unknown drawing part or occurrence: {sheet.part}")
        if sheet.target == "assembly" and estimates > 256:
            raise ValueError("Select a part sheet for an assembly with more than 256 occurrences")

    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as directory:
        root = Path(directory)
        if record:
            built = build_record(root, record)
            if source.branch != "main":
                built["branch"] = source.branch
        else:
            for name in ("assembly.step", "edit-tree.json", "reopened.json"):
                signed_copy(original, manifest, name, root)
            if generate:
                signed_copy(original, manifest, "assembly.glb", root)
            checked = json.loads((root / "reopened.json").read_text())
            if checked["sha256"] != pin["step_sha256"] or checked["placements"] != estimates:
                raise ValueError("STEP does not match the verified exchange result")
            built = {"source": tree["source"], "warnings": []}

        save(
            root,
            "drawing-request.json",
            {
                "pin": pin,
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
            "pages": report["pages"],
            "span_checks_passed": report["span_checks_passed"],
            "drawing_status": "review_only",
        }
        if not generate:
            return report
        if not summary["span_checks_passed"]:
            built["warnings"].append("DRAWING_SPAN_MISMATCH")
        built.update(drawings=summary, status="drawing_review")
        return publish(root, record, built) if record else publish_files(root, built)


def plan_drawing(request: Drawings):
    return drawing_run(request, generate=False)


def generate_drawing(request: Drawings):
    return drawing_run(request, generate=True)

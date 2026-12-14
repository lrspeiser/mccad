"""Pin exact CAD geometry for inspection, measurements and reference review."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Instance
from .cad_evidence import CADSource, NativeCADSource, pin_cad
from .packages import publish, publish_files, save
from .revisions import FeatureID, Sha
from .study import digest
from .validation import Strict

Topology = Literal["face", "edge", "vertex"]
Kind = Literal["occurrence", "face", "edge", "vertex", "connector", "interface", "feature"]
Point = Annotated[list[Annotated[float, Field(ge=-1e6, le=1e6)]], Field(min_length=3, max_length=3)]


class GeometryRef(Strict):
    source_id: Sha
    occurrence: Instance | None = None
    kind: Kind
    key: Instance

    @model_validator(mode="after")
    def scoped(self):
        if (self.occurrence is None) != (self.kind == "interface"):
            raise ValueError("Select an occurrence for each reference except a project interface")
        if self.kind in {"face", "edge", "vertex"} and not (
            len(self.key) == 64 and all(c in "0123456789abcdef" for c in self.key)
        ):
            raise ValueError("Use a topology reference returned by geometry_query")
        return self


class GeometryQuery(Strict):
    source: CADSource
    occurrence: Instance | None = None
    kind: Kind = "occurrence"
    at_mm: Point | None = None
    snap_mm: float = Field(default=0.25, gt=0, le=10)
    offset: int = Field(default=0, ge=0, le=8192)
    limit: int = Field(default=24, ge=1, le=64)

    @model_validator(mode="after")
    def scoped(self):
        if self.kind not in {"occurrence", "interface"} and self.occurrence is None:
            raise ValueError("Select an occurrence to query its geometry")
        if self.kind == "interface" and self.occurrence is not None:
            raise ValueError("Project interfaces are queried without an occurrence")
        if self.at_mm is not None and self.kind not in {"face", "edge", "vertex"}:
            raise ValueError("A pick point requires a face, edge or vertex query")
        return self


class ViewerEdges(Strict):
    source: NativeCADSource
    occurrence: Instance


class PointValue(Strict):
    point_mm: Point


Operand = GeometryRef | PointValue
MeasureKind = Literal["distance", "angle", "radius", "bounds", "axis_offset"]


class Measurement(Strict):
    id: FeatureID
    metric: MeasureKind
    first: Operand
    second: Operand | None = None
    min_value: float | None = Field(default=None, ge=0, le=1e6)
    max_value: float | None = Field(default=None, ge=0, le=1e6)

    @model_validator(mode="after")
    def inputs(self):
        pair = self.metric in {"distance", "angle", "axis_offset"}
        if pair != (self.second is not None):
            raise ValueError("Specify two operands for distance, angle and axis offset")
        if self.metric == "bounds" and (self.min_value is not None or self.max_value is not None):
            raise ValueError("Bounds have separate axes and cannot take a scalar limit")
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError("Specify an ordered measurement interval")
        return self


class GeometryMeasure(Strict):
    source: CADSource
    checks: list[Measurement] = Field(min_length=1, max_length=24)
    publish: bool = False

    @model_validator(mode="after")
    def distinct(self):
        if len({check.id for check in self.checks}) != len(self.checks):
            raise ValueError("Use a unique ID for each measurement")
        return self


class ReferenceResolve(Strict):
    source: CADSource
    target: CADSource
    reference: GeometryRef


def identity(pin):
    return digest({"schema": "mccad.geometry.v1", "pin": pin})


def _check_scope(reference, pinned):
    if reference.source_id != identity(pinned.pin):
        raise ValueError("Reference belongs to a different CAD revision. Use reference_resolve")
    if reference.occurrence is not None and reference.occurrence not in pinned.occurrences:
        raise ValueError("Unknown occurrence on pinned CAD")


def _capture(root, pinned, viewer):
    root.mkdir(mode=0o700, exist_ok=True)
    built = pinned.stage(root, viewer=viewer)
    save(
        root,
        "metrology-pin.json",
        {"pin": pinned.pin, "metadata": (pinned.record or {}).get("metadata")},
    )
    return built


def _run(root, mode, request):
    save(root, "metrology-request.json", {"mode": mode, "request": request.model_dump(mode="json")})
    worker("metrology_worker", root)
    report = json.loads((root / "geometry-review.json").read_text())
    if "error" in report:
        raise ValueError(report["error"])
    return report


def _directory():
    directory = outputs() / "v2"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


def geometry_query(request: GeometryQuery):
    pinned = pin_cad(request.source)
    if request.occurrence is not None and request.occurrence not in pinned.occurrences:
        raise ValueError("Unknown occurrence on pinned CAD")
    with TemporaryDirectory(dir=_directory()) as stage:
        root = Path(stage)
        _capture(root, pinned, False)
        return _run(root, "query", request)


def viewer_edges(request: ViewerEdges):
    pinned = pin_cad(request.source)
    if request.occurrence not in pinned.occurrences:
        raise ValueError("Unknown occurrence on pinned CAD")
    with TemporaryDirectory(dir=_directory()) as stage:
        root = Path(stage)
        _capture(root, pinned, False)
        return _run(root, "viewer_edges", request)


def stage_measurements(root, pinned, request):
    for check in request.checks:
        for reference in (check.first, check.second):
            if isinstance(reference, GeometryRef):
                _check_scope(reference, pinned)
    built = _capture(root, pinned, request.publish)
    return built, _run(root, "measure", request)


def geometry_measure(request: GeometryMeasure):
    pinned = pin_cad(request.source)
    with TemporaryDirectory(dir=_directory()) as stage:
        root = Path(stage)
        built, report = stage_measurements(root, pinned, request)
        if not request.publish:
            return report
        summary = {
            "measured": len(report["measurements"]),
            "failed": sum(row["passed"] is False for row in report["measurements"]),
            "source_id": report["source_id"],
        }
        built.update(status="geometry_review", geometry_review=summary)
        if summary["failed"]:
            built.setdefault("warnings", []).append("GEOMETRY_LIMIT")
        bundle = (
            publish(root, pinned.record, built) if pinned.record else publish_files(root, built)
        )
        return report | {"bundle": bundle}


def reference_resolve(request: ReferenceResolve):
    origin, target = pin_cad(request.source), pin_cad(request.target)
    _check_scope(request.reference, origin)
    kind = origin.pin["kind"]
    scope = "project" if kind == "native" else "source_sha256"
    if kind != target.pin["kind"] or origin.pin[scope] != target.pin[scope]:
        raise ValueError("Resolve references within the same native project or imported source")
    with TemporaryDirectory(dir=_directory()) as stage:
        root = Path(stage)
        _capture(root / "before", origin, False)
        _capture(root / "after", target, False)
        return _run(root, "resolve", request)


if __name__ == "__main__":
    import sys

    try:
        request = ViewerEdges.model_validate_json(sys.stdin.buffer.readline(8192))
        print(json.dumps(viewer_edges(request), allow_nan=False))
    except (ValueError, OSError, RuntimeError) as error:
        print(str(error)[:500], file=sys.stderr)
        raise SystemExit(1)

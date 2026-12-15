"""Local message exchange between the Mac viewer and its stdio MCP agent."""

import json
import os
import time
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import Field, JsonValue

from .api import outputs
from .assembly_edit import Handle, Instance
from .metrology import (
    GeometryMeasure,
    GeometryQuery,
    GeometryRef,
    Measurement,
    Operand,
    Point,
    geometry_measure,
    geometry_query,
)
from .packages import Artifact, artifact
from .revisions import Branch, Project
from .validation import Strict

VIEW_FILES = (
    "trial-wired.glb",
    "wired.glb",
    "robot.glb",
    "assembly.glb",
    "single.glb",
    "original.glb",
)


class Present(Strict):
    handle: Handle
    scene: str = Field(
        default="default",
        pattern=r"^(default|travel_witness|setup_[1-6]|candidate_([1-9]|[12][0-9]|3[0-6]))$",
    )
    highlights: list[Instance] = Field(default_factory=list, max_length=40)


class Selection(Strict):
    title: str = Field(max_length=260)
    run: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    part: Instance | None = None
    topology: GeometryRef | None = Field(default=None, exclude_if=lambda value: value is None)
    project: Project | None = None
    branch: Branch | None = None
    hit_mm: Point | None = None
    offset_mm: list[float] = Field(default_factory=list, max_length=3)
    candidate_clashes: list[Instance] = Field(default_factory=list, max_length=40)
    motion_time_s: float | None = Field(default=None, ge=0, le=600)
    viewport: dict[str, JsonValue] | None = None
    updated: float


def read_selection():
    path = outputs() / "desktop" / "selection.json"
    if not path.is_file() or path.stat().st_size > 131072:
        return None
    return Selection.model_validate_json(path.read_bytes())


def desktop_context() -> dict[str, object]:
    """Read the user's Mac viewer selection and its reversible translation preview."""
    state = read_selection()
    if state is None:
        return {"viewer_open": False}
    return {
        "viewer_open": time.time() - state.updated < 20,
        **state.model_dump(
            exclude={"updated", "motion_time_s", "project", "branch", "hit_mm", "viewport"}
        ),
        **({"motion_time_s": state.motion_time_s} if state.motion_time_s is not None else {}),
        **({"project": state.project, "branch": state.branch or "main"} if state.project else {}),
        **({"hit_mm": state.hit_mm} if state.hit_mm is not None else {}),
        **({"viewport": state.viewport} if state.viewport is not None else {}),
        "preview_scope": "CAD-axis translation and bounding-box candidates. Confirm intersections with the CAD kernel before issuing an edit.",
    }


class ViewerMeasurement(Strict):
    kind: Literal["occurrence", "face", "edge", "vertex"] = "occurrence"
    metric: Literal["bounds", "radius", "distance", "angle", "axis_offset"] = "bounds"
    second: Operand | None = None
    snap_mm: float = Field(default=0.25, gt=0, le=10)


def viewer_measure_selection(request: ViewerMeasurement) -> dict[str, object]:
    """Resolve a live native selection and measure it in the exact CAD kernel."""
    state = read_selection()
    if (
        state is None
        or time.time() - state.updated >= 20
        or not state.part
        or not state.project
        or not state.revision
    ):
        raise ValueError("Select an occurrence of an accepted native revision in the Mac viewer")
    if state.motion_time_s is not None or any(state.offset_mm):
        raise ValueError("Return to a static accepted revision to measure exact geometry")
    source = {
        "kind": "native",
        "project": state.project,
        "revision": state.revision,
        "branch": state.branch or "main",
    }
    reference = state.topology
    if reference and reference.kind == request.kind and reference.occurrence == state.part:
        candidate = {"reference": reference.model_dump()}
    else:
        point_mm = state.hit_mm if request.kind != "occurrence" else None
        if point_mm is None and request.kind != "occurrence":
            raise ValueError("Click the geometry in the viewer to resolve the exact topology")
        query = geometry_query(
            GeometryQuery(
                source=source,
                occurrence=state.part,
                kind=request.kind,
                at_mm=point_mm,
                snap_mm=request.snap_mm,
            )
        )
        candidate = query.get("match") if point_mm is not None else next(iter(query["items"]), None)
        if candidate is None:
            return {"status": query["status"], "selection": query}
    measurement = Measurement.model_validate(
        {
            "id": "viewer_selection",
            "metric": request.metric,
            "first": candidate["reference"],
            "second": request.second,
        }
    )
    report = geometry_measure(GeometryMeasure(source=source, checks=[measurement]))
    return {"status": "measured", "selection": candidate, "report": report}


def desktop_present(request: Present) -> dict[str, object]:
    """Open a signed result, optional travel_witness or setup_1 through setup_6 or robot candidate_1 through candidate_36 in the Mac app. Highlight occurrences, including wire_<branch>."""
    manifest = artifact(Artifact(handle=request.handle, name="manifest.json", limit=1))
    run = request.handle.split(".", 1)[0]
    path = outputs() / "v2" / run / "manifest.json"
    raw = path.read_bytes()
    if len(raw) != manifest["size"] or sha256(raw).hexdigest() != manifest["sha256"]:
        raise ValueError("manifest changed")
    info = json.loads(raw)
    viewer = next((name for name in VIEW_FILES if name in info["sha256"]), None)
    if request.scene == "travel_witness":
        prefix = "trial-" if "trial-wiring.json" in info["sha256"] else ""
        viewer = prefix + "travel-witness.glb"
    elif request.scene.startswith("candidate_"):
        viewer = request.scene.replace("_", "-") + ".glb"
    elif request.scene.startswith("setup_"):
        viewer = f"setup-{request.scene[-1]}-assembly.glb"
    if viewer is None or viewer not in info["sha256"]:
        raise ValueError("this bundle has no GLB review file")
    artifact(Artifact(handle=request.handle, name=viewer, limit=1))
    directory = outputs() / "desktop"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = {
        "run": run,
        "viewer_file": viewer,
        "highlights": request.highlights,
        "updated": time.time(),
    }
    with NamedTemporaryFile(mode="w", dir=directory, delete=False) as file:
        json.dump(data, file)
        staged = Path(file.name)
    try:
        os.replace(staged, directory / "present.json")
    finally:
        staged.unlink(missing_ok=True)
    return data

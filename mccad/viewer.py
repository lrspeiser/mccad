"""Send pinned review commands to the local Mac viewer and read its receipts."""

import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .api import outputs
from .assembly_edit import Handle, Instance
from .cad_evidence import NativeCADSource
from .design_workflow import WorkflowProject
from .desktop_bridge import VIEW_FILES, desktop_context
from .packages import Artifact, artifact, materialize, verified_manifest
from .review_issues import collect_issues, report_file
from .revisions import Materialize
from .study import digest
from .validation import Strict

RunID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
IssueID = Annotated[str, Field(pattern=r"^[a-f0-9]{24}$")]
Preset = Literal["isometric", "top", "front", "right"]


class ViewerBundle(Strict):
    kind: Literal["bundle"]
    handle: Handle


ViewerTarget = Annotated[ViewerBundle | NativeCADSource, Field(discriminator="kind")]


class ViewerOpen(Strict):
    target: ViewerTarget


class ViewerContext(Strict):
    command: RunID | None = None


class DesignPreview(WorkflowProject):
    section: Literal["environment", "options", "design", "simulate"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    concept: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9_]{0,47}$", exclude_if=lambda value: value is None
    )
    position: float | None = Field(default=None, ge=0, le=1, exclude_if=lambda v: v is None)
    movie: bool = Field(default=False, exclude_if=lambda v: not v)
    choice: str | None = Field(default=None, min_length=1, max_length=55)
    image: bool = False
    comparison: bool = Field(default=False, exclude_if=lambda value: not value)
    show: bool = False


def viewer_design_preview(request: DesignPreview) -> dict[str, object]:
    """List current Environment choices, or preview an exact choice label. With image=true
    return the native diagram as png_base64. Set section to environment, options or design
    to export the corresponding read-only summary. Optional concept is a current ID for design. comparison includes the latest saved layout comparison and any
    matching contact_request for viewer_path_compare. show selects in the open viewer. Omit choice to restore the
    saved direction. Use section simulate for local concept motion. Request image=true at
    position 0–1 or movie=true for mp4_base64. No model call, physics or project mutation.
    """
    if (request.position is not None or request.movie) and request.section != "simulate":
        raise ValueError("Use section simulate for a motion frame or movie")
    if request.movie and (request.image or request.position is not None):
        raise ValueError("Request one frame or one complete movie at a time")
    if request.section and (request.show or request.choice is not None or request.comparison):
        raise ValueError("Use section alone for a read-only summary")
    if request.concept and request.section != "design":
        raise ValueError("Supply a concept only with the design section")
    executable = os.environ.get("MCCAD_EXECUTABLE")
    if not executable:
        raise ValueError("Use Outpace for Mac to preview Design options.")
    proc = subprocess.run(
        [executable, "--design-preview"],
        check=False,
        input=request.model_dump_json(exclude={"show"}),
        capture_output=True,
        text=True,
        timeout=240 if request.movie else 20,
    )
    if proc.returncode:
        raise ValueError(proc.stderr.strip()[-300:] or "Cannot preview this choice")
    data = json.loads(proc.stdout)
    if request.show:
        data.update(
            enqueue(
                "design_preview",
                project=request.project,
                branch=request.branch,
                choice=request.choice,
                brief_version=data["brief_version"],
                question=data["question"],
            )
        )
    return data


class ViewerProduction(Strict):
    handle: Handle
    occurrence: Instance
    quantity: Literal[1, 100, 100000]
    route: Literal["make", "local", "offshore", "tool", "catalog", "auto"] | None = None
    batch_minor: int | None = Field(default=None, gt=0, le=100_000_000_000)
    cost_mode: Literal["home", "commercial"] | None = None
    bed_occurrences: list[Instance] | None = Field(default=None, min_length=1, max_length=32)
    slice_bed: bool = False

    @model_validator(mode="after")
    def validate_batch(self):
        if self.cost_mode and (self.quantity != 1 or self.route):
            raise ValueError("Choose one product and no route for shared-bed comparison")
        if not self.cost_mode and (self.slice_bed or self.bed_occurrences):
            raise ValueError("Choose home or commercial for shared-bed comparison")
        if self.bed_occurrences and len(set(self.bed_occurrences)) != len(self.bed_occurrences):
            raise ValueError("Select each occurrence only once")
        if self.batch_minor is not None and self.route in (None, "auto"):
            raise ValueError("Supply a route for the user-entered batch amount")
        return self


def viewer_production(request: ViewerProduction) -> dict[str, object]:
    """Select a CAD occurrence and batch in Parts. Optional route changes this part at this volume only. Optional batch_minor is a user-entered all-in line total in USD cents. Use auto to reset this part and quantity. For one product use cost_mode home or commercial and optional bed_occurrences. Set slice_bed to run local Bambu Studio. No edits, print orders or model calls."""
    root, manifest, view = verified_view(request.handle)
    names, _ = _snapshot(root, manifest)
    if names is not None and request.occurrence not in names:
        raise ValueError("Unknown occurrence in this model")
    return enqueue(
        "production",
        run=view["run"],
        occurrences=[request.occurrence],
        quantity=request.quantity,
        route=request.route,
        batch_minor=request.batch_minor,
        cost_mode=request.cost_mode,
        bed_occurrences=request.bed_occurrences,
        slice_bed=request.slice_bed,
    )


class ViewerHighlight(Strict):
    handle: Handle
    occurrences: list[Instance] = Field(default_factory=list, max_length=60)
    issue: IssueID | None = None
    mode: Literal["highlight", "isolate", "clear"] = "highlight"

    @model_validator(mode="after")
    def selections(self):
        if self.mode == "clear" and (self.issue or self.occurrences):
            raise ValueError("Clear a highlight without extra selections")
        if self.mode != "clear" and not (self.occurrences or self.issue):
            raise ValueError("Select an occurrence or a structured issue")
        return self


class ViewerCompare(Strict):
    baseline: ViewerTarget
    candidate: ViewerTarget


class ViewSection(Strict):
    axis: Literal["x", "y", "z"]
    at_mm: float = Field(ge=-10000, le=10000)
    keep: Literal["lower", "upper"] = "lower"


class ViewStyle(Strict):
    run: RunID
    part_colors: (
        Literal["Muted contrast", "Original colors", "Color by occurrence", "Color by mate group"]
        | None
    ) = None
    canvas: Literal["cad", "drawing"] | None = None
    preset: Preset | None = None
    projection: Literal["parallel", "perspective"] | None = None
    display: Literal["solid", "wireframe"] | None = None
    section: ViewSection | Literal["off"] | None = None
    hidden: list[Instance] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def option_given(self):
        if not self.model_dump(exclude={"run"}, exclude_none=True):
            raise ValueError("Specify a camera, display, section or visibility change")
        return self


def mailbox():
    return outputs() / "desktop" / "commands"


def enqueue(action, **data):
    directory = mailbox()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    command = uuid4().hex
    packet = {"id": command, "action": action, "created": time.time(), **data}
    with NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
        json.dump(packet, output, allow_nan=False)
        path = Path(output.name)
    try:
        os.replace(path, directory / f"{command}.json")
    finally:
        path.unlink(missing_ok=True)
    return {"command": command, "status": "queued"}


def verified_view(handle):
    root, manifest, _, checksum = verified_manifest(handle)
    viewer = next((name for name in VIEW_FILES if name in manifest["sha256"]), None)
    if viewer is None:
        raise ValueError("This bundle does not contain a Mac viewer model")
    artifact(Artifact(handle=handle, name=viewer, limit=1))
    return (
        root,
        manifest,
        {"run": manifest["run"], "manifest_sha256": checksum, "viewer_file": viewer},
    )


def resolved_target(target):
    if isinstance(target, ViewerBundle):
        handle = target.handle
    else:
        bundle = materialize(
            Materialize(project=target.project, branch=target.branch, revision=target.revision)
        )
        handle = bundle["handle"]
    return handle, verified_view(handle)


def _snapshot(root, manifest):
    plan = report_file(root, manifest, "plan.json")
    if plan:
        model, marks = plan["model"], plan["fingerprints"]
        snapshot = {
            name: {
                "definition": digest(
                    [row["part"], marks["feature." + model["parts"][row["part"]]["body"]]]
                ),
                "pose": plan["placements"][name],
            }
            for name, row in model["occurrences"].items()
        }
        fit = report_file(root, manifest, "vendor-fit.json", {})
        if "robot.glb" in manifest["sha256"]:
            for corner, pose in fit.get("poses", {}).items():
                for index in range(fit.get("vendor_solids_per_module", 0)):
                    snapshot[f"{corner}-x2-{index}"] = {
                        "definition": digest([fit["source_sha256"], index]),
                        "pose": pose,
                    }
        return snapshot, "native"
    exchange = report_file(root, manifest, "edit-tree.json")
    if exchange:
        return {
            row["id"]: {"definition": row["ref"], "pose": row["matrix"]}
            for row in exchange["instances"]
        }, "exchange"
    if manifest.get("variant") == "source":
        original = report_file(root, manifest, "tree.json")
        if original:
            return {
                row["id"]: {
                    "definition": f"{manifest['source']}:{row['ref']}",
                    "pose": row["matrix"],
                }
                for row in original["instances"]
            }, "exchange"
    return None, None


def describe(root, manifest, view):
    provenance = report_file(root, manifest, "provenance.json", {})
    issues = collect_issues(root, manifest)
    info = {
        **view,
        "revision": manifest.get("revision"),
        "project": provenance.get("project", manifest.get("project")),
        "status": manifest.get("status"),
        "mass_g": manifest.get("mass_g"),
        "solids": manifest.get("solids"),
        "interference_count": manifest.get(
            "interference_count", manifest.get("summary", {}).get("interference_count")
        ),
        "issue_count": len(issues),
        "issues": issues[:30],
    }
    return info


def difference(left, right):
    first, kind = _snapshot(*left)
    second, other = _snapshot(*right)
    if first is None or second is None or kind != other:
        return {"status": "unavailable", "changes": []}
    if kind == "exchange" and left[1].get("source") != right[1].get("source"):
        return {"status": "unavailable", "changes": []}
    changes = []
    for key in sorted(first.keys() | second.keys()):
        if key not in first:
            tags = ["added"]
        elif key not in second:
            tags = ["removed"]
        else:
            tags = []
            if first[key]["definition"] != second[key]["definition"]:
                tags.append("definition")
            if first[key]["pose"] != second[key]["pose"]:
                tags.append("placement")
        if tags:
            changes.append({"occurrence": key, "changes": tags})
    return {"status": "compared", "basis": kind, "changes": changes[:200], "total": len(changes)}


def viewer_open(request: ViewerOpen) -> dict[str, object]:
    """Open an authorized signed result or materialize an accepted native revision."""
    handle, (root, manifest, view) = resolved_target(request.target)
    label = describe(root, manifest, view)
    return enqueue("open", target=view) | {"handle": handle, "view": label}


def viewer_context(request: ViewerContext) -> dict[str, object]:
    """Read the live selection and viewport plus an optional command receipt."""
    context = desktop_context()
    if request.command:
        path = mailbox() / f"{request.command}.receipt"
        queued = mailbox() / f"{request.command}.json"
        context["receipt"] = (
            json.loads(path.read_text())
            if path.is_file()
            else {"id": request.command, "status": "queued" if queued.is_file() else "unknown"}
        )
    return context


def viewer_highlight(request: ViewerHighlight) -> dict[str, object]:
    """Mark or isolate named occurrences or a signed issue in its open model."""
    root, manifest, view = verified_view(request.handle)
    targets = set(request.occurrences)
    if request.issue:
        item = next(
            (row for row in collect_issues(root, manifest) if row["id"] == request.issue), None
        )
        if item is None or not item["occurrences"]:
            raise ValueError("The issue does not identify occurrences in this model")
        targets.update(item["occurrences"])
    names, _ = _snapshot(root, manifest)
    if names is not None and not targets.issubset(names):
        raise ValueError("Unknown occurrence in this model")
    return enqueue("highlight", run=view["run"], mode=request.mode, occurrences=sorted(targets))


def viewer_compare(request: ViewerCompare) -> dict[str, object]:
    """Present two signed models with shared camera coordinates and linked diagnostics."""
    left_handle, (left, left_manifest, left_view) = resolved_target(request.baseline)
    right_handle, (right, right_manifest, right_view) = resolved_target(request.candidate)
    if left_view["run"] == right_view["run"]:
        raise ValueError("Choose two different signed results")
    report = {
        "baseline": describe(left, left_manifest, left_view),
        "candidate": describe(right, right_manifest, right_view),
        "difference": difference((left, left_manifest), (right, right_manifest)),
    }
    return enqueue("compare", report=report) | {
        **report,
        "baseline_handle": left_handle,
        "candidate_handle": right_handle,
    }


def viewer_set_view(request: ViewStyle) -> dict[str, object]:
    """Switch the canvas between cad and drawing or change the camera, part colors, clipping, wireframe or visibility on the pinned open model."""
    options = request.model_dump(exclude={"run"}, exclude_none=True, mode="json")
    return enqueue("style", run=request.run, style=options)


class ViewerLibraries(Strict):
    install: Literal["geometry", "vision", "gpu", "physics", "numerics", "meshing"] | None = None


def viewer_libraries(request: ViewerLibraries) -> dict[str, object]:
    """List packaged Mac libraries, download sizes and cache state. Set install to prefetch one for offline use."""
    from .components import libraries

    return libraries(request.install)


class ViewerFiles(Strict):
    operation: Literal[
        "list", "open", "delete", "restore", "start_fresh", "restore_all", "empty_trash"
    ] = "list"
    version: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    entry: str | None = Field(default=None, min_length=1, max_length=180)
    confirm: bool = False

    @model_validator(mode="after")
    def scoped_operation(self):
        single = self.operation in ("open", "delete", "restore")
        if single != (self.entry is not None):
            raise ValueError("Supply an entry ID only for open, delete or restore")
        if self.operation != "list" and not self.version:
            raise ValueError("List Files first and supply its version")
        if self.operation == "empty_trash" and not self.confirm:
            raise ValueError("Confirm requesting permanent deletion of all Trash entries")
        if self.operation in ("delete", "start_fresh") and not self.confirm:
            raise ValueError("Confirm moving the selected entries to Outpace Trash")
        return self


def viewer_files(request: ViewerFiles) -> dict[str, object]:
    """List the Mac Files sidebar, open a design with its chat, or queue a Trash action. List first. Open requires a design entry from the current list and its version.
    Use confirm=true for delete, start_fresh or empty_trash after user approval.
    Empty Trash requires final approval on the Mac and permanently removes local project data.
    Check viewer_context for the final receipt.
    """
    path = outputs() / "desktop" / "files.json"
    if not path.is_file():
        raise ValueError("Open Outpace to publish its Files list")
    snapshot = json.loads(path.read_bytes())
    if request.operation == "list":
        return snapshot
    if snapshot["version"] != request.version:
        raise ValueError("Files changed. List Files again")
    library = snapshot["library"]
    if not library["ready"]:
        raise ValueError("Wait for the active operation to finish")
    if request.operation == "open" and not request.entry.startswith("design/"):
        raise ValueError("Open a design entry to restore its CAD and chat")
    scope = "trash" if request.operation in ("restore", "restore_all", "empty_trash") else "files"
    if not any(request.entry is None or row["id"] == request.entry for row in library[scope]):
        raise ValueError("No matching entry in the requested list")
    return enqueue(
        "library", operation=request.operation, version=request.version, entry=request.entry
    )

"""Scoped review receipts and visual evidence for signed native CAD previews."""

import re
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from .goal_design import DesignGoals
from .validation import Strict

RunID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Vector = Annotated[list[float], Field(min_length=3, max_length=3)]


class AccessTest(Strict):
    start_mm: Vector
    direction: Vector
    length_mm: float = Field(gt=0, le=1e5)
    tool_diameter_mm: float = Field(gt=0, le=1e4)


class DrawingWindow(Strict):
    image_index: int = Field(ge=1)
    crop: list[int] = Field(min_length=4, max_length=4)
    view: Literal["XZ", "YZ", "XY"]
    flip: bool = False


def tool_clearance(solids, test):
    """Sweep a cylindrical tool from its starting plane over a straight approach."""
    import cadquery as cq

    if cq.Vector(*test.direction).Length < 1e-8:
        raise ValueError("Give the direction of insertion")
    sweep = cq.Solid.makeCylinder(
        test.tool_diameter_mm / 2,
        test.length_mm,
        cq.Vector(*test.start_mm),
        cq.Vector(*test.direction).normalized(),
    )
    collisions = []
    for i, solid in enumerate(solids):
        common = solid.intersect(sweep)
        if not common.isValid():
            raise ValueError("Unresolved sweep intersection")
        volume = sum(abs(x.Volume()) for x in common.Solids())
        if volume > 1e-6:
            collisions.append({"solid": i + 1, "overlap_mm3": round(volume, 6)})
    return {
        "status": "blocked" if collisions else "clear",
        "hits": collisions,
        "input": test.model_dump(),
        "scope": "Straight cylindrical tool sweep against the current solids only.",
    }


def evidence(goals, brief):
    """Only map actual measurement records. Do not grade a preference from model prose."""
    rows = []
    for idx, goal in enumerate(goals.objectives, 1):
        checks = [
            check
            for check in (brief or {}).get("checks", [])
            if re.match(rf"^G{idx}\b", check["label"], re.IGNORECASE)
        ]
        labels = {row["status"] for row in checks}
        status = (
            "failed" if "failed" in labels else "passed" if labels == {"passed"} else "unverified"
        )
        rows.append(
            {
                "rank": idx,
                "outcome": goal.outcome,
                "required": goal.required,
                "status": status,
                "test": goal.test,
                "details": [row["detail"] for row in checks],
            }
        )
    return rows


def render_review(shape, path, run, wall=1.0, access=None, overlay=None):
    import numpy as np

    from .design_guard import annotate, compare_view, proposal, screen
    from .solids import extents
    from .step_board import raster

    solids = shape.Solids()
    if not solids:
        raise ValueError("No solids in the current STEP")
    if len(solids) > 96 or len(shape.Faces()) > 16000:
        raise ValueError("Inspect a smaller subassembly for this detailed section review.")
    measured = screen(shape, wall)
    bounds = extents(shape)

    def mesh():
        for part in solids:
            v, t = part.tessellate(0.12, 0.18)
            if t:
                yield np.array([p.toTuple() for p in v]), np.array(t)

    board = raster(bounds, mesh())
    flags = measured["issues"]
    annotate(board, bounds, flags).save(path / f"review-{run}.png")
    data = {
        "run": run,
        "flags": flags,
        "sections": measured["sections"],
        "threshold": wall,
        "scope": measured["scope"],
        "partial": measured["partial"],
        "proposal": proposal(flags),
        "bounds_mm": bounds,
        "solids": len(solids),
        "valid": shape.isValid(),
    }
    if access:
        data["access"] = tool_clearance(solids, access)
    if overlay:
        from PIL import Image

        source, window = overlay
        with Image.open(source) as image:
            out, info = compare_view(board, image, window.crop, window.view, window.flip)
        out.save(path / f"overlay-{run}.png")
        data["overlay"] = {**info, "image_index": window.image_index}
    return data


def _scope(context, path, run):
    from .design_review import project
    from .project_parts import stored_result

    if not re.fullmatch("[a-f0-9]{32}", run) or not (
        context.viewed_run == run
        or any((path / f"{name}-{run}.json").is_file() for name in ("option", "iteration"))
    ):
        raise ValueError("Select current CAD or a preview from this turn")
    root, manifest = stored_result(run)
    if project(root, manifest) != (context.project, context.branch):
        raise ValueError("Choose CAD from the attached project and branch")
    revision = (
        manifest.get("base") if manifest.get("status") == "preview" else manifest.get("revision")
    )
    if revision != context.base:
        raise ValueError("Reopen the current revision before reviewing")
    return root, manifest


def inspect(context, path, run, wall=1.0, access=None, window=None):
    from .delivery import signed_bytes

    root, manifest = _scope(context, path, run)
    overlay = None
    if window:
        from .design_workflow import WorkflowProject, review_inputs

        info, images = review_inputs(
            WorkflowProject(project=context.project, branch=context.branch)
        )
        if window.image_index > len(images):
            raise ValueError("Choose an attached image by its one-based index")
        import json

        pin = path / "workflow-pin.json"
        if not pin.is_file() or info["version"] != json.loads(pin.read_text())["expected_version"]:
            raise ValueError("References changed. Refresh the chat first.")
        overlay = (images[window.image_index - 1], window)
    import cadquery as cq

    with tempfile.TemporaryDirectory() as work:
        file = Path(work) / "assembly.step"
        file.write_bytes(signed_bytes(root, manifest, "assembly.step"))
        shape = cq.Compound.makeCompound(cq.importers.importStep(str(file)).vals())
    review = render_review(shape, path, run, wall, access, overlay)
    if review["solids"] > 1:
        from .assembly_inspection import inspect_solids
        from .project_parts import json_file

        # A signed preview already has a measured receipt. For older published
        # models use the verified STEP read above, never caller-supplied bodies.
        if "assembly-verification.json" in manifest["sha256"]:
            result = json_file(root, manifest, "assembly-verification.json")
            if result["summary"]["step_sha256"] != manifest["sha256"]["assembly.step"]:
                raise ValueError("Assembly verification belongs to a different STEP")
        else:
            result = inspect_solids(
                shape.Solids(), json_file(root, manifest, "properties.json", {})
            )
        review["assembly_check"] = result["summary"]
    return review


def register(server, context, path):
    @server.tool()
    def propose_design_goals(goals: DesignGoals) -> dict[str, object]:
        """Suggest an ordered product mission, objectives with acceptance tests and hard limits. The user must confirm in Goals. This cannot change active goals."""
        return {"proposal": goals.model_dump(), "status": "awaiting user review"}

    @server.tool()
    def assembly_verify(run: RunID) -> dict[str, object]:
        """Reopen the visible assembly or this turn's staged preview and independently check static fit, contact groups, overlaps, ambiguous seats and potential alignment offsets. Confirm hypotheses with dimensions or mates. Never applies edits."""
        from .assembly_inspection import InspectAssembly, inspect_bundle
        from .design_review import local_handle

        _, manifest = _scope(context, path, run)
        result = inspect_bundle(InspectAssembly(handle=local_handle(run)))
        if result["assembly_check"]["step_sha256"] != manifest["sha256"]["assembly.step"]:
            raise ValueError("Reopen the selected assembly and try again")
        return result

    @server.tool()
    def inspect_design_goals(
        run: RunID,
        review_below_mm: Annotated[float, Field(gt=0, le=1000)] = 1.0,
        access: AccessTest | None = None,
        drawing: DrawingWindow | None = None,
    ) -> dict[str, object]:
        """Independently screen the current or staged signed STEP for assembly fit, orientation, open paths and thin partitions. Optionally sweep a tool cylinder and compare a tight orthographic image crop in original pixels (left,top,right,bottom). Return measurements, not approval."""
        return inspect(context, path, run, review_below_mm, access, drawing)

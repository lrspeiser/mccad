"""Preserve a native generator only when its complete rebuilt assembly matches a tested swap."""

import math

from pydantic import Field

from .assembly_edit import Handle
from .delivery import signed_bytes
from .design_workflow import WorkflowProject
from .packages import save, verified_manifest
from .revisions import Custom, Key, Sha, Write, compile_model, digest, trial_record


class RobotHybrid(WorkflowProject):
    comparison: Handle
    candidate: str = Field(pattern=r"^candidate-([1-9]|[12][0-9]|3[0-6])$")
    base: Sha | None = None
    key: Key


def same_assembly(plan, frame, donor, members, delta):
    """Check each part's transitive feature fingerprint, density, position and orientation."""
    if plan["placements"].keys() != frame["placements"].keys():
        return False
    for key, pose in plan["placements"].items():
        parent = donor if key in members else frame
        original = parent["placements"][key]
        before = parent["model"]["occurrences"][key]["part"]
        after = plan["model"]["occurrences"][key]["part"]
        if plan["fingerprints"]["part." + after] != parent["fingerprints"]["part." + before]:
            return False
        expected = (
            [v + d for v, d in zip(original["origin"], delta, strict=True)]
            if key in members
            else original["origin"]
        )
        if math.dist(expected, pose["origin"]) > 1e-6 or pose["rotation"] != original["rotation"]:
            return False
    return True


def attach_sources(root, report, robots, pins):
    from .robot_inputs import swerve_setup
    from .swerve import Swerve

    candidates = {}
    for r, p in zip(robots, pins, strict=True):
        if not (r.module and p.record and p.record["source"].get("swerve")):
            continue
        setup, params = swerve_setup(p, r.id)
        if setup.module and set(r.module.members) == set(setup.module.members):
            candidates[r.id] = p.record, params
    for row in report["cases"]:
        if not (
            row["passed"]
            and row["hybrid"]
            and row["frame"] in candidates
            and row["module"] in candidates
        ):
            continue
        frame, a = candidates[row["frame"]]
        donor, b = candidates[row["module"]]
        req = frame["source"]["swerve"] | {"payload": donor["source"]["swerve"]["payload"]}
        job = Swerve.model_validate(req)
        desired = a | {"payload": b["payload"]}
        trial = next(
            (
                t
                for t in job.candidates()
                if t.parameters == desired and all(c.evidence()["passed"] for c in t.checks)
            ),
            None,
        )
        if trial is None:
            continue
        source = job.source(trial)
        plan = compile_model(source.graph)
        group = next(r.module.members for r in robots if r.id == row["module"])
        if same_assembly(plan, frame["plan"], donor["plan"], set(group), row["translation_mm"]):
            row["source_file"] = row["id"] + "-source.json"
            row["model_sha256"] = digest(plan["model"])
            save(root, row["source_file"], source.model_dump())


def hybrid_command(request):
    root, manifest, _, _ = verified_manifest(request.comparison)
    if manifest.get("status") != "robot_comparison" or (
        manifest.get("project"),
        manifest.get("branch"),
    ) != (request.project, request.branch):
        raise ValueError("Use the comparison's project and branch")
    row = next(
        (item for item in manifest["comparison"]["cases"] if item["id"] == request.candidate), None
    )
    if not row or not (row["passed"] and row.get("source_file")):
        raise ValueError("Choose a passing hybrid with verified native source")
    source = Custom.model_validate_json(signed_bytes(root, manifest, row["source_file"]))
    command = Write(
        project=request.project,
        branch=request.branch,
        base=request.base,
        key=request.key,
        source=source,
    )
    if trial_record(command)["model_sha256"] != row["model_sha256"]:
        raise ValueError(
            "The project would alter the tested geometry. Review its parameter bindings."
        )
    return command


def robot_hybrid_preview(request: RobotHybrid) -> dict[str, object]:
    """Rebuild a passing native swerve hybrid as a checked, editable revision preview. Requires an exact match to every tested part and pose. Use change_commit only after review."""
    from .change import preview

    return preview(hybrid_command(request))

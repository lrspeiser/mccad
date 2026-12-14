"""Published CAD checkpoints and the geometry evidence shown while a design runs."""

import json
from typing import Annotated, Literal

from pydantic import Field

from .api import outputs
from .delivery import signed_bytes
from .packages import verified_manifest
from .revisions import Sha
from .validation import Strict

Phase = Literal["wireframe", "placement", "fit"]
Token = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


def placements(run):
    plan = outputs() / "v2" / run / "plan.json"
    return json.loads(plan.read_text())["placements"]


def describe_step(path, result, phase, label):
    checkpoint = max(
        path.glob("iteration-*.json"),
        key=lambda file: file.stat().st_mtime_ns,
        default=None,
    )
    changes = []
    if checkpoint is not None:
        before = placements(json.loads(checkpoint.read_text())["id"])
        after = placements(result["run"])
        for name in sorted(before.keys() & after.keys()):
            old, new = before[name], after[name]
            moved = [round(b - a, 6) for a, b in zip(old["origin"], new["origin"], strict=True)]
            rotated = old["rotation"] != new["rotation"]
            if any(moved) or rotated:
                changes.append({"occurrence": name, "translation_mm": moved, "rotated": rotated})
    return {
        "id": result["run"],
        "label": label,
        "phase": phase,
        "solids": result["solids"],
        "interference_count": result["interference_count"],
        "changes": changes[:60],
        "highlights": sorted({key for clash in result["issues"] for key in clash["occurrences"]}),
        "brief_checks": result.get("brief_checks"),
        "exact_wireframe": "wireframe.json" in result["sha256"],
    }


class Candidate(Strict):
    turn: Token
    option: Token
    revision: Sha


def read_candidate(context, turn_path, candidate):
    previous = turn_path(candidate.turn)
    receipt = json.loads((previous / f"option-{candidate.option}.json").read_text())
    root, manifest, _, _ = verified_manifest(receipt["handle"])
    target = (context.project, context.branch, context.base, candidate.revision, candidate.option)
    signed = (
        manifest.get("project"),
        manifest.get("branch", "main"),
        manifest.get("base"),
        manifest.get("revision"),
        manifest["run"],
    )
    if manifest.get("status") != "preview" or signed != target:
        raise ValueError("That preview is no longer attached to this project's current revision")
    command = json.loads(signed_bytes(root, manifest, "command.json"))
    return {
        "source": json.loads(signed_bytes(root, manifest, "source.json")),
        "metadata": command.get("metadata"),
        "preview_revision": manifest["revision"],
        "brief_checks": manifest.get("brief_checks"),
    }

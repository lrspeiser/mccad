"""Published CAD checkpoints and the geometry evidence shown while a design runs."""

import json
import os
from typing import Annotated, Literal

from pydantic import Field

from .assembly_edit import Handle
from .brief_checks import Contract, scope_for
from .change import preview
from .delivery import BundleRef, signed_bytes
from .packages import verified_manifest
from .revisions import Branch, Project, Sha, Write
from .validation import Strict

Phase = Literal["wireframe", "placement", "fit"]
Token = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


def describe_step(result, phase, label):
    return {
        "id": result["run"],
        "label": label,
        "phase": phase,
        **{
            k: result[k]
            for k in (
                "scope",
                "removed_occurrences",
                "changed_part_ids",
                "repaired_pairs",
                "previous_checkpoint",
            )
            if k in result
        },
        "issues": result["issues"][:40],
        "solids": result["solids"],
        "interference_count": result["interference_count"],
        "changes": result.get("placement_changes", []),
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
    return draft_from_manifest(root, manifest)


def draft_from_manifest(root, manifest):
    command = json.loads(signed_bytes(root, manifest, "command.json"))
    return {
        "source": json.loads(signed_bytes(root, manifest, "source.json")),
        "metadata": command.get("metadata"),
        "preview_revision": manifest["revision"],
        "brief_checks": manifest.get("brief_checks"),
    }


class DesignCheckpoint(Strict):
    request: Write
    label: str = Field(min_length=1, max_length=80)
    phase: Phase
    brief: str = Field(default="", max_length=6000)
    checks: Contract | None = None
    previous: Handle | None = None


class DesignReview(Strict):
    request: Write
    label: str = Field(min_length=1, max_length=80)
    brief: str = Field(default="", max_length=6000)
    checks: Contract
    previous: Handle | None = None


def checkpoint(request: DesignCheckpoint):
    result = preview(
        request.request,
        brief=(scope_for([request.brief]), request.checks),
        phase=request.phase,
        previous=request.previous,
        label=request.label,
    )
    return result | {"checkpoint": describe_step(result, request.phase, request.label)}


def review_design(request: DesignReview):
    return preview(
        request.request,
        brief=(scope_for([request.brief]), request.checks),
        previous=request.previous,
        label=request.label,
    )


def read_design_preview(request: BundleRef):
    root, manifest, _, _ = verified_manifest(request.handle)
    if manifest.get("status") != "preview":
        raise ValueError("Open a signed native preview to inspect the proposed design")
    command = json.loads(signed_bytes(root, manifest, "command.json"))
    return {
        "preview": manifest,
        "source": json.loads(signed_bytes(root, manifest, "source.json")),
        "metadata": command.get("metadata"),
    }


class ChatPreview(Strict):
    project: Project
    branch: Branch = "main"
    run: Token


def project_chat_preview(request: ChatPreview) -> dict[str, object]:
    """Inspect a local chat checkpoint or option by ID from project_chat_read. Returns its exact graph, metadata and checks without applying or switching versions."""
    from .design_review import local_handle
    from .project_chat import ProjectChatRead, saved_project_chat

    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Chat preview inspection requires a local workspace")
    chat = saved_project_chat(ProjectChatRead(project=request.project, branch=request.branch)) or {}
    versions = [
        *(chat.get("options") or []),
        *(row.get("iteration") for row in chat.get("messages", [])),
    ]
    if not any(isinstance(item, dict) and item.get("id") == request.run for item in versions):
        raise ValueError("Select a checkpoint or preview attached to this chat")
    record = read_design_preview(BundleRef(handle=local_handle(request.run)))
    manifest = record["preview"]
    if (manifest.get("project"), manifest.get("branch", "main"), manifest.get("run")) != (
        request.project,
        request.branch,
        request.run,
    ):
        raise ValueError("The preview does not belong to this chat")
    return record

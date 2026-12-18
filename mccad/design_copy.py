"""Create a detached CAD draft from the exact saved version on screen."""

import json
from uuid import uuid4

from pydantic import Field

from .chat_tools import Context, profile, turn_path
from .delivery import signed_bytes
from .packages import save
from .project_parts import Token, stored_result
from .revisions import Branch, Project, Read, Sha, load
from .validation import Strict


class DesignCopy(Strict):
    project: Project
    branch: Branch
    run: Token
    revision: Sha
    title: str = Field(min_length=1, max_length=80)


async def copy_design(request: DesignCopy):
    root, manifest = stored_result(request.run)
    if (
        manifest["run"] != request.run
        or manifest.get("project") != request.project
        or manifest.get("branch", "main") != request.branch
        or manifest.get("revision") != request.revision
    ):
        raise ValueError("That version belongs to a different design. Reopen it before copying.")
    if "source.json" not in manifest["sha256"]:
        raise ValueError("This view has no editable source. Choose a saved CAD version.")
    source = json.loads(signed_bytes(root, manifest, "source.json"))
    if manifest.get("status") == "preview":
        command = json.loads(signed_bytes(root, manifest, "command.json"))
        metadata = command.get("metadata")
        if not metadata and manifest.get("base"):
            metadata = load(Read(project=request.project, revision=manifest["base"])).get(
                "metadata"
            )
    else:
        record = load(Read(project=request.project, revision=request.revision))
        metadata = record.get("metadata")
    # A fresh project also isolates history, workflow, the model session and exports.
    # Never carry over another project's approval, tests or pending tool calls.
    project = "design-" + uuid4().hex[:12]
    turn = uuid4().hex
    path = turn_path(turn)
    path.mkdir(parents=True, exist_ok=False)
    save(path, "context.json", Context(project=project).model_dump())
    result = await profile(path).call_tool(
        "change_preview",
        {
            "request": {
                "project": project,
                "source": source,
                "metadata": {**(metadata or {}), "title": request.title},
                "key": turn,
            },
            "label": request.title,
        },
    )
    _, option = result
    if not option.get("id") or option.get("kind") == "electromechanical":
        raise ValueError("Choose a completed, editable mechanical design to copy.")
    return {"project": project, "turn": turn, "option": option}

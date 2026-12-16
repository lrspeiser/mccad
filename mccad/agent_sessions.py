"""Give external agents the same frozen brief and review tools as a native chat turn."""

import asyncio
import fcntl
import json
from typing import Annotated
from uuid import uuid4

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field, JsonValue

from .api import outputs
from .assembly_edit import Handle
from .brief_checks import scope_for
from .chat_iterations import draft_from_manifest
from .chat_tools import Context, profile
from .design_review import project as scope_project
from .packages import save, sha, verified_manifest
from .revisions import Branch, Project, Sha, ledger, require_head, sign
from .validation import Strict


class StartSession(Strict):
    project: Project
    branch: Branch = "main"
    base: Sha | None = None
    brief: str = Field(min_length=1, max_length=6000)
    viewed: Handle | None = None
    sketch: Handle | None = None


class SessionTool(Strict):
    session: Handle
    tool: Annotated[str, Field(pattern=r"^[a-z][a-z_0-9]{0,63}$")]
    arguments: dict[str, JsonValue] | None = None


def _pin(ctx):
    with ledger() as db:
        require_head(db, ctx.project, ctx.branch, ctx.base)


def _receipt(folder):
    return (
        folder.name
        + "."
        + sign(
            "agent-session:"
            + folder.name
            + ":"
            + sha(folder / "context.json")
            + ":"
            + sha(folder / "brief-scope.json")
            + (
                ":" + sha(folder / "candidate.json")
                if (folder / "candidate.json").is_file()
                else ""
            )
        )
    )


def agent_session_start(request: StartSession) -> dict[str, object]:
    """Open a branch-pinned CAD chat tool session. Use agent_session_tool to inspect or run any listed action. No LLM or automatic approval."""
    _pin(request)
    run = None
    draft = None
    viewed = request.viewed
    if request.sketch:
        from .design_review import local_handle
        from .sketch_chat import reference

        ink, _ = reference(request)
        if not viewed and ink["viewed_run"]:
            viewed = local_handle(ink["viewed_run"])
    if viewed:
        root, m, *_ = verified_manifest(viewed)
        if (
            scope_project(root, m) != (request.project, request.branch)
            or (m.get("base") if m.get("status") == "preview" else m.get("revision"))
            != request.base
        ):
            raise ValueError("Open the same project branch and base")
        run = m["run"]
        if m.get("status") == "preview" and {"command.json", "source.json"} <= set(m["sha256"]):
            draft = draft_from_manifest(root, m)
    ctx = Context(
        project=request.project,
        branch=request.branch,
        base=request.base,
        viewed_run=run,
        sketch=request.sketch,
    )
    folder = outputs() / "agent-sessions" / uuid4().hex
    folder.mkdir(mode=0o700, parents=True)
    save(folder, "context.json", ctx.model_dump())
    if draft:
        save(folder, "candidate.json", draft)
    save(folder, "brief-scope.json", scope_for([request.brief]).model_dump())
    return {
        "session": _receipt(folder),
        "context": ctx.model_dump(),
        "tools": sorted(tool.name for tool in asyncio.run(profile(folder).list_tools())),
    }


def agent_session_tool(request: SessionTool) -> dict[str, object]:
    """Omit arguments to get the input schema. Pass arguments to run a scoped tool. Use change_commit separately for an approved native option."""
    folder = outputs() / "agent-sessions" / request.session.split(".")[0]
    if not folder.is_dir() or request.session != _receipt(folder):
        raise ValueError("Unknown or modified agent session")
    with (folder / "turn.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        context = Context.model_validate_json((folder / "context.json").read_bytes())
        _pin(context)
        client = profile(folder)
        if request.arguments is None:
            for tool in asyncio.run(client.list_tools()):
                if tool.name == request.tool:
                    return {
                        "tool": tool.name,
                        "description": tool.description,
                        "inputSchema": tool.inputSchema,
                    }
            raise ValueError("Unknown session tool")
        try:
            content = asyncio.run(client.call_tool(request.tool, request.arguments))
        except ToolError as exc:
            raise ValueError(str(exc)) from exc
        if not isinstance(content, tuple) or not isinstance(content[1], dict):
            raise TypeError("Expected a structured tool response")
        result = content[1]
        if isinstance(result.get("id"), str) and len(result["id"]) == 32 and result["id"].isalnum():
            for kind in ("option", "iteration"):
                path = folder / f"{kind}-{result['id']}.json"
                if path.is_file():
                    result["handle"] = json.loads(path.read_bytes())["handle"]
        return result


class Handoff(Strict):
    session: Handle
    title: str = Field(min_length=1, max_length=120)
    options: list[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]] = Field(
        min_length=1,
        max_length=6,
        description="Ordered IDs from this session. The first is selected for review.",
    )


def agent_session_handoff(request: Handoff) -> dict[str, object]:
    """Copy up to six signed session previews into a new Mac project conversation. Never replace existing chat or apply a design."""
    import os
    import shutil

    from .chat_tools import turn_path
    from .revisions import Conflict

    folder = outputs() / "agent-sessions" / request.session.split(".")[0]
    if not folder.is_dir() or request.session != _receipt(folder):
        raise ValueError("Unknown or modified agent session")
    if len(set(request.options)) != len(request.options):
        raise ValueError("Choose distinct option IDs")
    with (folder / "turn.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        context = Context.model_validate_json((folder / "context.json").read_bytes())
        _pin(context)
        desktop = outputs() / "desktop"
        destination = desktop / "conversations" / context.project / (context.branch + ".json")
        if destination.exists():
            raise Conflict(
                "This conversation already exists. Use desktop_present to review without replacing chat."
            )
        receipts = []
        for run in request.options:
            path = folder / f"option-{run}.json"
            if not path.is_file():
                raise ValueError("Choose an option from this session")
            option = json.loads(path.read_bytes())
            _, m, *_ = verified_manifest(option["handle"])
            if (
                m.get("status"),
                m.get("run"),
                m.get("revision"),
                m.get("project"),
                m.get("branch", "main"),
                m.get("base"),
            ) != (
                "preview",
                run,
                option["revision"],
                context.project,
                context.branch,
                context.base,
            ):
                raise ValueError("Preview does not belong to this project and base")
            receipts.append(option)
        turn = uuid4().hex
        target = turn_path(turn)
        target.mkdir(mode=0o700, parents=True)
        try:
            for name in (
                "context.json",
                "brief-scope.json",
                "brief-contract.json",
                "brief-contract-version.json",
            ):
                if (folder / name).is_file():
                    shutil.copyfile(folder / name, target / name)
            for option in receipts:
                save(target, f"option-{option['id']}.json", option)
            history = {
                "project": context.project,
                "branch": context.branch,
                "revision": context.base,
                "sketch": context.sketch,
                "title": request.title,
                "turn": turn,
                "optionsTurn": turn,
                "viewedRun": request.options[0],
                "isDraft": context.base is None,
                "messages": [],
                "options": [
                    {k: v for k, v in option.items() if k != "handle"} for option in receipts
                ],
            }
            save(target, "conversation.json", history)
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                os.link(target / "conversation.json", destination)
            except FileExistsError as error:
                raise Conflict("This conversation already exists") from error
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        # In a brand-new desktop workspace only, make the new review the first view.
        try:
            os.link(target / "conversation.json", desktop / "chat-history.json")
        except FileExistsError:
            pass
        (desktop / "agent-arrival").touch()
        return {
            "project": context.project,
            "branch": context.branch,
            "title": request.title,
            "options": request.options,
            "applied": False,
        }

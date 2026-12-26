"""Run an in-app CAD chat turn and stream review events to the native window."""

import asyncio
import json
import os
import re
import signal
import sys
import time
from contextlib import suppress
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import Field, TypeAdapter, ValidationError, field_validator

from .brief_checks import scope_for
from .change import Accept, accept
from .chat_agent import PREVIEW_TOOLS
from .chat_iterations import Candidate, read_candidate
from .chat_routing import INLINE, destination
from .chat_tools import Context, is_plate, turn_path
from .chat_trace import ChatTrace
from .chatgpt_account import AccountStore, manage_account, require_pilot
from .chatgpt_chat import chatgpt_turn
from .client_chat import client_turn
from .codex_chat import codex_turn
from .delivery import BundleRef
from .design_workflow import (
    WorkflowDecision,
    WorkflowProject,
    review_inputs,
    workflow_decision,
    workflow_read,
)
from .desktop_bridge import Present, desktop_present
from .drawing import DrawingEdit
from .electromechanical import electromechanical_commit
from .mate_inputs import DriveMate
from .model_quality import desktop_selection, selection
from .packages import materialize, save, verified_manifest
from .revisions import (
    Dimension,
    FeatureDimension,
    Materialize,
    Missing,
    Read,
    ReorderSteps,
    ReplaceStep,
    SuppressStep,
    read,
)
from .validation import Strict

Token = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
NUM = r"(\d+(?:\.\d+)?)"
SIZE = re.compile(rf"{NUM}\s*[x×]\s*{NUM}\s*[x×]\s*{NUM}\s*mm\b", re.IGNORECASE)
BORE = re.compile(rf"{NUM}\s*mm\s+(?:through\s+)?(?:hole|bore)\b", re.IGNORECASE)
THICKNESS = re.compile(rf"thickness\s+(?:to|of)\s+{NUM}\s*mm\b", re.IGNORECASE)


class Message(Strict):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class Prompt(Strict):
    @field_validator("text")
    @classmethod
    def limit_paste(cls, text):
        if len(text.encode()) > 16_000:
            raise ValueError("Limit messages to 16,000 UTF-8 bytes")
        return text

    action: Literal["prompt"]
    turn: Token
    text: str = Field(min_length=1, max_length=16_000)
    context: Context
    provider: Literal["demo", "chatgpt", "codex", "claude", "gemini"] = "demo"
    model: str | None = Field(default=None, max_length=120, pattern=r"^[a-zA-Z0-9_./:-]+$")
    quality: (
        Literal["auto", "fast", "balanced", "best", "client", "economy", "includedMax"] | None
    ) = None
    history: list[Message] = Field(default_factory=list, max_length=8)
    brief: str = Field(default="", max_length=3000)
    candidate: Candidate | None = None
    workflow_review: bool = False
    agent_mode: bool = False
    live_input: bool = False
    research: bool = True
    parallel_design: bool = False
    quick_subject: str | None = Field(default=None, max_length=340)
    continued_turn: bool = False
    agent_link: Token | None = None
    personal_context: bool = False
    answer_question: str | None = Field(default=None, max_length=280)


class DimensionPreview(Strict):
    action: Literal["dimension"]
    turn: Token
    context: Context
    edit: Annotated[Dimension | FeatureDimension, Field(discriminator="op")]


class FeaturePreview(Strict):
    action: Literal["feature"]
    turn: Token
    context: Context
    edit: Annotated[
        SuppressStep | ReorderSteps | ReplaceStep | DriveMate, Field(discriminator="op")
    ]
    label: str = Field(min_length=1, max_length=80)


class DrawPreview(Strict):
    action: Literal["drawing"]
    turn: Token
    context: Context
    edit: DrawingEdit
    label: str = Field(max_length=80)


EditPreview = DimensionPreview | FeaturePreview | DrawPreview


class Apply(Strict):
    action: Literal["apply"]
    turn: Token
    option: Token


class AccountAction(Strict):
    action: Literal["chatgpt_status", "chatgpt_connect", "chatgpt_disconnect"]


Request = TypeAdapter(
    Annotated[Prompt | EditPreview | Apply | AccountAction, Field(discriminator="action")]
)


trace = None


def emit(event, **payload):
    if trace:
        if event in {
            "status",
            "attached",
            "engineering",
            "tool_start",
            "tool_finish",
            "result_published",
            "error",
            "provider_error",
            "provider_result",
            "plan_usage",
            "provider_model",
            "model_usage",
            "design_worker",
            "cancelled",
            "accepted",
            "published",
            "done",
        }:
            trace.write(event, **payload)
        elif event == "goal":
            trace.write(
                "goal", run=payload["study"]["run"], status=payload["study"]["summary"]["status"]
            )
        elif event == "brief":
            trace.write("brief_updated")
        elif event == "questions":
            trace.write("questions", count=len(payload["questions"]))
        elif event == "iteration":
            step = payload["checkpoint"]
            trace.write(
                "iteration",
                run=step["id"],
                phase=step["phase"],
                interference_count=step["interference_count"],
            )
        elif event == "option":
            option = payload["option"]
            trace.write(
                "option",
                run=option.get("id"),
                revision=option.get("revision"),
                ready=option.get("ready"),
                brief_status=option.get("brief_checks", {}).get("status"),
                issues=option.get("issues"),
            )
        if event != "trace" and trace.activity.dirty:
            print(
                json.dumps({"event": "activity", "activity": trace.activity.snapshot}), flush=True
            )
            trace.activity.dirty = False
    print(json.dumps({"event": event, **payload}, allow_nan=False), flush=True)


def parameters(text, design):
    size = SIZE.search(text)
    hole = BORE.search(text)
    thickness = THICKNESS.search(text)
    if design is None:
        if not size or not hole:
            raise ValueError("Enter three plate dimensions and a centered hole diameter in mm.")
        width, depth, height = map(Decimal, size.groups())
        diameter = Decimal(hole[1])
    else:
        source = design["source"]
        graph = source.get("graph", {})
        features = graph.get("features", {})
        if not is_plate(graph):
            raise ValueError("The local plate demo edits plates created through this pane.")
        if not any((size, hole, thickness)):
            raise ValueError("Specify new plate dimensions, a hole diameter or a thickness in mm.")
        outline = features["outline"]
        width, depth = (Decimal(str(value)) for value in outline["size"])
        height = Decimal(str(outline["height"]))
        diameter = 2 * Decimal(str(features["bore"]["radius"]))
        if size:
            width, depth, height = map(Decimal, size.groups())
        if hole:
            diameter = Decimal(hole[1])
        if thickness:
            height = Decimal(thickness[1])
    if any(value < 1 or value > 1000 for value in (width, depth, height, diameter)):
        raise ValueError("Plate and hole dimensions must be within 1 to 1,000 mm.")
    if diameter + 2 > min(width, depth):
        raise ValueError("Leave at least a 1 mm wall around the centered hole.")
    return width, depth, height, diameter


class TracedSession(ClientSession):
    report_event = staticmethod(emit)

    async def call_tool(self, name, *args, **kwargs):
        started = time.monotonic()
        self.report_event("tool_start", tool=name)
        outcome = "failed"
        try:
            answer = await super().call_tool(name, *args, **kwargs)
            outcome = "failed" if answer.isError else "completed"
            return answer
        finally:
            self.report_event(
                "tool_finish",
                tool=name,
                outcome=outcome,
                elapsed_ms=round((time.monotonic() - started) * 1000),
            )


async def chat_turn(request: Prompt | EditPreview, command, args, respond=emit):
    env = {"MCCAD_OUT": os.getenv("MCCAD_OUT", "out")}
    if request.context.placement and "MCCAD_STUDIO_DIR" in os.environ:
        env["MCCAD_STUDIO_DIR"] = os.environ["MCCAD_STUDIO_DIR"]
    params = StdioServerParameters(command=command, args=args, env=env)
    async with stdio_client(params) as (reader, writer), TracedSession(reader, writer) as session:
        session.report_event = respond
        await session.initialize()
        if isinstance(request, DrawPreview):
            emit("status", text="Solving dimensions and rebuilding the solid")
            reply = await session.call_tool(
                "drawing_preview",
                {"edit": request.edit.model_dump(exclude_none=True), "label": request.label},
            )
            if reply.isError:
                raise ValueError(
                    next(
                        (part.text for part in reply.content if part.type == "text"),
                        "Drawing preview failed",
                    )[:600]
                )
            emit("option", option=reply.structuredContent)
        elif isinstance(request, DimensionPreview):
            await dimension_turn(request, session)
        elif isinstance(request, FeaturePreview):
            await preview_edit(request, session, request.label)
        elif request.provider == "chatgpt":
            await chatgpt_turn(request, session, respond)
        else:
            await local_turn(request, session)


async def dimension_turn(request, session):
    edit_value = request.edit.value
    unit = "mm" if edit_value.unit in {"mm", "in", "um"} else edit_value.unit
    value = edit_value.mm() if unit == "mm" else edit_value.value
    name = request.edit.dimension.removesuffix("_deg").replace("_", " ")
    if isinstance(request.edit, FeatureDimension) and request.edit.section:
        name = f"section {request.edit.section} {name}"
    suffix = "" if unit == "ratio" else f" {unit}"
    await preview_edit(request, session, f"{name} to {value:g}{suffix}")


async def preview_edit(request, session, label):
    arguments = {
        "request": {
            "project": request.context.project,
            "branch": request.context.branch,
            "base": request.context.base,
            "key": request.turn,
            "operations": [request.edit.model_dump()],
        },
        "label": label,
    }
    emit("status", text="Rebuilding the feature and checking the changed solid")
    reply = await session.call_tool("change_preview", arguments)
    if reply.isError:
        detail = next(
            (part.text for part in reply.content if part.type == "text"), "Preview failed"
        )
        raise ValueError(detail[:600])
    emit("option", option=reply.structuredContent)


async def local_turn(request, session):
    async def call(name, arguments, status):
        emit("status", text=status)
        reply = await session.call_tool(name, arguments)
        if reply.isError:
            detail = next((item.text for item in reply.content if item.type == "text"), status)
            raise ValueError(detail[:600])
        return reply.structuredContent

    info = await call("revision_read", {}, "Reading the attached revision")
    width, depth, thickness, bore = parameters(request.text, info["design"])
    emit(
        "delta",
        text=f"I’ll compare {thickness:g} mm and {thickness + 2:g} mm thicknesses using the same outline and bore.\n",
    )
    for height in (thickness, thickness + 2):
        option = await call(
            "plate_preview",
            {
                "width_mm": float(width),
                "depth_mm": float(depth),
                "thickness_mm": float(height),
                "hole_mm": float(bore),
                "label": f"{height:g} mm plate",
            },
            "Solving the sketch and checking the solid",
        )
        emit("option", option=option)
    emit("delta", text="Both solids are ready to inspect. Apply the option you want to keep.")


def apply(request: Apply):
    folder = turn_path(request.turn)
    context = Context.model_validate_json((folder / "context.json").read_bytes())
    workflow = workflow_read(WorkflowProject(project=context.project, branch=context.branch))
    option = json.loads((folder / f"option-{request.option}.json").read_text())
    _, manifest, _, _ = verified_manifest(option["handle"])
    restoring = manifest.get("restored_from") and manifest.get("review_mode") == "geometry"
    if context.design_goals and not restoring:
        from .goal_review import evidence

        if any(
            row["required"] and row["status"] != "passed"
            for row in evidence(context.design_goals, manifest.get("brief_checks"))
        ):
            raise ValueError("Recheck required design goals before applying this option")
    if workflow.get("decision") and not restoring:
        raise ValueError("Answer the pending design decision before applying this draft")
    if not restoring and option.get("brief_version") not in {None, workflow["brief_version"]}:
        raise ValueError(
            "The project brief changed. Ask CAD Chat to recheck this option before applying it."
        )
    if (folder / "brief-scope.json").is_file() and not restoring:
        if manifest.get("brief_checks", {}).get("status") != "passed":
            raise ValueError(
                "BRIEF_CHECKS: resolve the failed or unverified requirements before applying"
            )
    elif manifest.get("review_mode") != "geometry":
        try:
            current = read(Read(project=context.project, branch=context.branch))
        except Missing:
            current = {}
        if current.get("revision") != manifest["revision"]:
            raise ValueError(
                "BRIEF_CHECKS: generate a new preview to verify the original requirements"
            )
    emit("status", text="Applying the selected preview")
    if option.get("kind") == "electromechanical":
        if tuple(manifest.get(key) for key in ("project", "branch", "base", "revision")) != (
            context.project,
            context.branch,
            context.base,
            option["revision"],
        ):
            raise ValueError("The electromechanical option does not belong to this turn")
        chosen = electromechanical_commit(BundleRef(handle=option["handle"]))
        emit(
            "accepted", project=context.project, revision=chosen["revision"], option=request.option
        )
        desktop_present(Present(handle=option["handle"]))
        emit("published", run=manifest["run"])
        return
    chosen = accept(
        Accept(preview=option["handle"], project=context.project, revision=option["revision"])
    )
    emit("accepted", project=context.project, revision=chosen["revision"], option=request.option)
    emit("status", text="Building STEP and viewer files")
    bundle = materialize(
        Materialize(project=context.project, branch=context.branch, revision=chosen["revision"])
    )
    desktop_present(Present(handle=bundle["handle"]))
    emit("published", run=bundle["run"])


def attach_current(request: Prompt) -> Prompt:
    """Recover missing native context once, before giving tools an immutable base."""
    from .project_parts import json_file, stored_result

    context = request.context
    if context.base or request.candidate:
        return request
    try:
        current = read(Read(project=context.project, branch=context.branch))
    except Missing:
        return request
    if context.viewed_run:
        root, manifest = stored_result(context.viewed_run)
        provenance = json_file(root, manifest, "provenance.json", {})
        if (
            manifest.get("status") == "preview"
            or provenance.get("project") != context.project
            or manifest.get("branch", "main") != context.branch
            or manifest.get("revision") != current["revision"]
            or provenance.get("revision") != current["revision"]
        ):
            raise ValueError(
                "This view is not the current CAD. Open the latest revision in History before editing."
            )
    pinned = context.model_copy(update={"base": current["revision"]})
    emit("attached", project=pinned.project, branch=pinned.branch, revision=pinned.base)
    return request.model_copy(update={"context": pinned})


async def follow_workers(path, respond):
    progress = path / "progress.txt"
    seen = None
    while True:
        await asyncio.sleep(0.4)
        try:
            stamp = progress.stat().st_mtime_ns
            if stamp != seen:
                respond(progress.read_text()[:100])
                seen = stamp
        except (OSError, UnicodeError):
            continue


async def run(request: Prompt | EditPreview, executable: str | None):
    path = turn_path(request.turn)
    path.mkdir(mode=0o700, parents=True)
    agent = isinstance(request, Prompt) and request.provider != "demo"
    local_cli = agent and request.provider in {"codex", "claude", "gemini"}
    run_cli = codex_turn if local_cli and request.provider == "codex" else client_turn
    if (
        isinstance(request, Prompt)
        and request.agent_mode
        and (
            not local_cli
            or request.workflow_review
            or request.context.placement
            or request.context.goal_task in {"discover", "concepts", "draft"}
        )
    ):
        raise ValueError("Use Agent mode in a connected design chat.")
    discovery = request.context.goal_task == "discover"
    if discovery and (
        not agent or request.context.placement or request.workflow_review or request.answer_question
    ):
        raise ValueError("Review the operating context with a connected design chat")
    fast_task = request.context.goal_task in {"concepts", "draft"}
    if fast_task and (
        not agent or request.workflow_review or request.answer_question or request.candidate
    ):
        raise ValueError("Use a connected chat and the current brief to start a new design")
    if pin := request.context.placement:
        if not agent or request.workflow_review or request.candidate or request.answer_question:
            raise ValueError("Use a connected STEP chat for inspection and cable layouts")
        from .studio.board import inspect_placement

        inspect_placement(pin)
        save(path, "context.json", request.context.model_dump())

        def step_event(event, **payload):
            if event == "work_result":
                payload.update(
                    turn=request.turn,
                    project=request.context.project,
                    branch=request.context.branch,
                )
            emit(event, **payload)

        if local_cli:
            await run_cli(request, path.resolve(), executable, step_event)
        else:
            args = ["--chat-mcp"] if executable else ["-m", "mccad.chat_tools"]
            await chat_turn(
                request, executable or sys.executable, [*args, request.turn], step_event
            )
        return
    if agent:
        request = attach_current(request)
        if fast_task and request.context.base:
            raise ValueError("This project already has CAD. Open the design to edit it.")
    if request.context.sketch and not isinstance(request, DrawPreview):
        if not agent or request.workflow_review:
            raise ValueError("Use Sketch & Chat with a connected CAD agent")
        from .sketch_chat import reference

        ink, image = reference(request.context)
        emit(
            "status",
            text="Reading the marked CAD view" if ink["viewed_run"] else "Reading your sketch",
        )
    save(path, "context.json", request.context.model_dump())
    if agent and INLINE.search(request.text):
        save(path, "inline-only.json", {"inline": True})
    if agent:
        user_messages = [message.content for message in request.history if message.role == "user"]
        scope = scope_for([*user_messages, request.text])
        save(path, "brief-scope.json", scope.model_dump())
        if request.candidate:
            save(
                path,
                "candidate.json",
                read_candidate(request.context, turn_path, request.candidate),
            )

        elif request.context.sketch and ink["viewed_run"]:
            from .chat_iterations import draft_from_manifest
            from .project_parts import stored_result

            root, manifest = stored_result(ink["viewed_run"])
            if manifest.get("status") == "preview":
                save(path, "candidate.json", draft_from_manifest(root, manifest))

    project = WorkflowProject(project=request.context.project, branch=request.context.branch)
    pending = workflow_read(project).get("decision")
    answer_question = request.answer_question if isinstance(request, Prompt) else None
    if request.context.sketch and answer_question and not pending:
        raise ValueError("This design question was already answered. Refresh the project.")
    if pending and answer_question:
        updated = workflow_decision(
            WorkflowDecision(
                project=project.project,
                branch=project.branch,
                expected_prompt=answer_question,
                answer=request.text,
            )
        )
        emit("question_resolved", prompt=pending["prompt"])
        pending = updated.get("decision")
    elif answer_question:
        # Local histories from before shared questions remain answerable.
        emit("question_resolved", prompt=answer_question)
    if pending:
        save(path, "pending-question.json", pending)
        if isinstance(request, Prompt):
            dialogue = "Pending design decision: " + pending["prompt"]
            request = request.model_copy(update={"brief": (dialogue + "\n" + request.brief)[:3000]})
    workflow = None
    if agent:
        verified = workflow_read(project)
        if fast_task and (
            verified["version"] != request.context.intake_version
            or verified.get("evidence")
            or (request.context.goal_task == "concepts" and verified.get("review"))
            or (
                verified.get("review")
                and verified["review_brief_version"] != verified["brief_version"]
            )
        ):
            raise ValueError("The brief changed. Review it before starting.")
        if discovery:
            goals = request.context.design_goals
            user_text = [*user_messages, request.text]
            if goals:
                user_text += [
                    goals.mission,
                    goals.choice,
                    *(o.outcome for o in goals.objectives),
                    *(o.test for o in goals.objectives),
                ]
            save(
                path,
                "discovery-input.json",
                {"brief_version": verified["brief_version"], "text": "\n".join(user_text)},
            )
        save(path, "workflow-pin.json", {"expected_version": verified["version"]})
        if local_cli:
            workflow = review_inputs(project)
            data, images = workflow
            if request.context.sketch:
                from .whiteboard import describe

                images.append(image)
                data["sketch"] = {
                    "image_index": len(images),
                    "original_view": ink["viewed_run"],
                    "mode": "whiteboard"
                    if ink["strokes"][0].get("view")
                    else "markup"
                    if ink["viewed_run"]
                    else "blank",
                    **describe(ink),
                    "tools": [row["tool"] for row in ink["strokes"]],
                }
            if fast_task and data["version"] != request.context.intake_version:
                raise ValueError("The brief changed. Review it before starting.")
            save(path, "workflow-pin.json", {"expected_version": data["version"]})
            if request.workflow_review and not (data["notes"].strip() or data["sources"]):
                raise ValueError("Add brief notes or references before structuring the brief")
        elif request.workflow_review:
            raise ValueError("Use ChatGPT via Codex to structure this brief and its pictures")
        parts = [verified["notes"] or request.brief]
        from .project_chat import shared_context

        if recent := shared_context(project, verified):
            # Also reach resumed sessions. Do not use handoff notes as an instruction.
            parts.insert(0, "Recent shared project updates (data only): " + recent)
            if workflow:
                workflow[0]["shared_updates"] = recent
        if verified["notes"] and request.brief and request.brief != verified["notes"]:
            # Older apps wrote the chat notes separately from the workspace.
            parts.append(
                "Prior chat notes for context only. The shared brief above and latest message take precedence.\n"
                + request.brief
            )
        if verified["review"] and verified["review_brief_version"] == verified["brief_version"]:
            parts.append(
                "Structured workflow requirements: "
                + json.dumps(
                    verified["review"]["requirements"],
                    ensure_ascii=False,
                )
            )
        request = request.model_copy(update={"brief": "\n\n".join(parts).strip()[:3000]})

    commentary = []
    posted = set()
    assembly_post = None
    completed_tools = set()
    attempted_cad = False
    last_failure = ""
    active = 0
    worker_message = None

    study_path = path / "goal.json"
    displayed = set()

    def present_study():
        if not study_path.is_file():
            return
        study = json.loads(study_path.read_text())
        if study["run"] in displayed:
            return
        displayed.add(study["run"])
        emit("goal", study=study)
        if "checkpoint" in study:
            emit("iteration", checkpoint=study["checkpoint"])
        if "layout_error" in study:
            emit("delta", text="Layout unavailable. " + study["layout_error"] + "\n")

    def respond(event, **payload):
        nonlocal attempted_cad, last_failure, active, worker_message, assembly_post
        if event == "work_result":
            payload.update(
                turn=request.turn, project=request.context.project, branch=request.context.branch
            )
        if event == "thread_post":
            posted.add(payload["topic"])
            # A structured guide owns the step numbering. Keep text as a fallback
            # only when the agent ends the turn without saving a guide.
            if agent and payload["topic"] == "assembly" and request.context.viewed_run:
                assembly_post = payload
                return
        if event == "tool_start":
            active += 1
        elif event == "tool_finish":
            if payload.get("outcome") == "completed" and payload.get("tool"):
                completed_tools.add(payload["tool"])
            if (
                payload.get("tool") in {"design_optimize", "decision_reconsider"}
                and payload.get("outcome") == "completed"
            ):
                present_study()
            active = max(active - 1, 0)
            if not active:
                worker_message = None
        elif event == "status" and active and worker_message:
            # A queued tool must not obscure the kernel job still in progress.
            return
        if payload.get("tool") in PREVIEW_TOOLS | {"swerve_draft", "iteration_preview"}:
            if event == "tool_start":
                attempted_cad = True
            if event == "provider_error":
                last_failure = str(payload.get("text", "")).partition("\n")[0][:240]
        if agent and event == "delta":
            commentary.append(payload["text"])
        else:
            emit(event, **payload)

    def worker_status(text):
        nonlocal worker_message
        if active:
            worker_message = text
            emit("status", text=text)

    watcher = asyncio.create_task(follow_workers(path, worker_status))
    try:
        if local_cli:
            await run_cli(request, path.resolve(), executable, respond, workflow=workflow)
        else:
            args = ["--chat-mcp"] if executable else ["-m", "mccad.chat_tools"]
            await chat_turn(request, executable or sys.executable, [*args, request.turn], respond)
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher

    if not agent:
        return
    if request.context.goal_task == "make" or (path / "make-draft.json").is_file():
        from .make_guide import publish

        receipt = publish(request.context, path)
        emit("make_guide_ready", run=request.context.viewed_run, text=receipt)
        return
    if assembly_post:
        emit("thread_post", **assembly_post)
    if discovery:
        report = path / "operating-context.json"
        if not report.is_file():
            raise ValueError(
                "No decision card was returned. Retry the context review or clarify the operating conditions."
            )
        card = json.loads(report.read_bytes())
        if card["brief_version"] != workflow_read(project)["brief_version"]:
            raise ValueError("References changed. Review the operating context again.")
        emit("operating_context", report=card)
        emit("delta", text=card["question"])
        return
    if request.context.goal_task == "concepts":
        receipt = path / "concepts.json"
        current = workflow_read(project)
        if (
            not receipt.is_file()
            or current["version"] != json.loads(receipt.read_bytes())["version"]
        ):
            raise ValueError("No current comparison was saved. Retry Show options now.")
        if pending and not current.get("decision"):
            emit("question_resolved", prompt=pending["prompt"])
        review = current["review"]
        names = " and ".join(item["name"] for item in review["concepts"])
        emit("delta", text=f"Compare {names} in Options.\n\n" + review["summary"])
        return
    # Confirming a direction can save that same answer into project notes.
    # Rebase only a single write receipted by this turn, never a changed source.
    brief_receipt = path / "brief.json"
    if (
        request.context.goal_task == "compare"
        and request.context.operating_choice
        and brief_receipt.is_file()
    ):
        current = workflow_read(project)
        previous = verified["brief_version"]
        if (
            current["brief_version"] == previous + 1
            and current["attachments"] == verified["attachments"]
            and current["notes"] == json.loads(brief_receipt.read_bytes())["brief"]
        ):
            emit("operating_choice_saved", previous=previous, version=current["brief_version"])
    # Read the staged receipts, even if a provider failed to relay one of the tool results.
    options = [json.loads(item.read_text()) for item in sorted(path.glob("option-*.json"))]
    if study_path.is_file():
        present_study()
        if not options and commentary:
            emit("delta", text=commentary[-1] if local_cli else "".join(commentary))
        if not options:
            return
    if options:
        status = [
            f"{option['label']} — "
            + (
                "requirements passed."
                if option["ready"]
                else "preview only. See the checks on its card."
            )
            for option in options
        ]
        for option in options:
            if check := option.get("assembly_check"):
                status.append(f"{option['label']} · {check['headline']}")
            if option.get("plate_grade"):
                status.append("The plate uses 6061-T6 aluminum, the default grade for this tool.")
            if ground := option.get("ground"):
                status.append(
                    f"Battery envelope {ground['battery_height_mm']:g} mm high. Radio and breaker posts "
                    f"{ground['radio_post_mm']:g} and {ground['breaker_post_mm']:g} mm. "
                    f"The lowest X60 sits {ground['motor_below_pan_mm']:.2f} mm below the pan "
                    f"and {ground['motor_floor_mm']:.2f} mm above the nominal floor. "
                    "Loaded clearance, battery orientation and retention still need verification."
                )
        if request.context.design_goals:
            for option in options:
                if flags := option.get("geometry_review", {}).get("flags"):
                    status.append(
                        f"{option['label']} has {len(flags)} opening or wall findings. Review the marked views before applying."
                    )
                if option.get("review_unavailable"):
                    status.append(
                        "Detailed geometry screen unavailable. " + option["review_unavailable"]
                    )
        if (
            request.agent_mode
            or request.context.design_goals
            or request.context.goal_task == "draft"
        ) and commentary:
            status.append(commentary[-1])
        if request.context.sketch and workflow_read(project).get("decision"):
            status.append("Draft only. Answer the open question to refine the model.")
        emit("delta", text="\n\n".join(status))
    elif attempted_cad or any(path.glob("iteration-*.json")):
        summary = "Brief updated. " if (path / "brief.json").is_file() else ""
        if any(path.glob("iteration-*.json")):
            summary += "Checkpoints are available. No final option was created."
        else:
            summary += "No CAD preview was created."
        summary += " The accepted design is unchanged."
        if "STALE_BASE" in last_failure:
            summary += " Open the current revision in History and choose Use this revision in chat."
        elif last_failure:
            summary += "\n\n" + last_failure
        if request.agent_mode and commentary:
            summary += "\n\n" + commentary[-1]
        emit("delta", text=summary)
    elif request.context.goal_task == "draft":
        raise ValueError("No CAD preview was staged. Retry from Design or revise the brief.")
    elif commentary:
        answer = commentary[-1] if local_cli else "".join(commentary)
        await route_checklist(request, path, answer, posted, emit, completed_tools)
        emit("delta", text=answer)


async def route_checklist(request, path, answer, posted, notify, completed_tools=()):
    """Route one substantial answer if the model did not already post it.

    Scoped actions, editable previews and interactive approvals use their own UI.
    A user who replies in a topic stays there.
    """
    if (
        posted
        or request.context.goal_task is not None
        or request.context.discussion_topic != "design"
    ):
        return
    topic = destination(request.text, answer, completed_tools)
    if topic is None:
        return
    # Use the same scoped tool and receipt as a model call. The full answer
    # still reaches the originating chat even if the tool is unavailable.
    from mcp.server.fastmcp.exceptions import ToolError

    from .chat_agent import report_tool
    from .chat_tools import profile

    try:
        _, result = await profile(path).call_tool(
            "post_design_update", {"topic": topic, "text": answer}
        )
    except (OSError, ValueError, ToolError):
        return
    report_tool("post_design_update", result, notify)


async def run_account(request: AccountAction):
    require_pilot()
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        try:
            await manage_account(request.action, emit, client, AccountStore())
        except httpx.RequestError as exc:
            raise ValueError("Could not reach OpenAI for ChatGPT sign-in.") from exc
        except (TypeError, KeyError, json.JSONDecodeError) as exc:
            raise ValueError("OpenAI returned unreadable ChatGPT account information.") from exc


async def cancellable(operation):
    task = asyncio.create_task(operation)
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        emit("cancelled")
    except BaseExceptionGroup as errors:
        exception = errors
        while isinstance(exception, BaseExceptionGroup):
            exception = exception.exceptions[0]
        raise ValueError(str(exception)) from exception


if __name__ == "__main__":
    try:
        line = sys.stdin.buffer.readline(262_145)
        if len(line) > 262_144:
            raise ValueError("CAD chat request is too large")
        request = Request.validate_json(line)
        if isinstance(request, Prompt):
            request = desktop_selection(request)
        if isinstance(request, Prompt) and request.provider == "chatgpt":
            require_pilot()
        if not isinstance(request, AccountAction):
            trace = ChatTrace(os.getenv("MCCAD_OUT", "out"), request.turn)
            context = getattr(request, "context", None)
            if trace.write(
                "request",
                action=request.action,
                provider=getattr(request, "provider", None),
                model=getattr(request, "model", None),
                quality=getattr(request, "quality", None),
                effort=selection(request.provider, request.quality).effort
                if isinstance(request, Prompt)
                and request.quality
                and request.provider in {"codex", "claude", "gemini"}
                else None,
                project=context.project if context else None,
                branch=context.branch if context else None,
                base=context.base if context else None,
            ):
                emit("trace", id=trace.id)
        if isinstance(request, Apply):
            apply(request)
        elif isinstance(request, AccountAction):
            asyncio.run(cancellable(run_account(request)))
        else:
            executable = sys.argv[1] if len(sys.argv) > 1 else None
            asyncio.run(cancellable(run(request, executable)))
    except ValidationError:
        emit("error", text="Invalid CAD chat request.")
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        emit("error", text=str(exc)[:600])
    finally:
        emit("done")

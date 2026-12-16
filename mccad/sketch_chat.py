"""Revision-pinned vector references shared by Sketch & Chat and external agents."""

import base64
import io
import json
import math
import os
import secrets
from typing import Literal
from uuid import uuid4

from PIL import Image, ImageDraw
from pydantic import Field

from .api import outputs
from .assembly_edit import Handle
from .design_workflow import WorkflowProject
from .packages import save, sha
from .picture import Drawing, ImagePreview, Point, prepare_image
from .revisions import Sha, ledger, require_head, sign
from .validation import Strict


class Ink(Strict):
    tool: Literal["pen", "line", "box", "oval", "arrow"]
    color: Literal["blue", "red", "green"] = "blue"
    points: list[Point] = Field(min_length=2, max_length=2048)


class SketchInput(WorkflowProject):
    base: Sha | None = None
    width: int = Field(ge=64, le=2048)
    height: int = Field(ge=64, le=2048)
    strokes: list[Ink] = Field(min_length=1, max_length=128)
    viewed_run: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    background_png: str | None = Field(
        default=None,
        max_length=6_000_000,
        description="For markup only, a base64 PNG of the viewed run at canvas resolution.",
    )


class SketchRef(WorkflowProject):
    base: Sha | None = None
    sketch: Handle
    include_png: bool = False


def _pin(ctx):
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Sketch & Chat needs a local workspace")
    with ledger() as db:
        require_head(db, ctx.project, ctx.branch, ctx.base)


def _background(request):
    if request.viewed_run is None and request.background_png is None:
        return Image.new("RGB", (request.width, request.height), "white")
    if not request.viewed_run or not request.background_png:
        raise ValueError("Send both the displayed CAD run and its PNG for markup")
    from .design_review import project
    from .project_parts import stored_result

    root, m = stored_result(request.viewed_run)
    base = m.get("base") if m.get("status") == "preview" else m.get("revision")
    if project(root, m) != (request.project, request.branch) or base != request.base:
        raise ValueError("Mark up the current design or one of its previews")
    try:
        data = base64.b64decode(request.background_png, validate=True)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if image.size != (request.width, request.height) or image.is_animated:
                raise ValueError("Match the canvas to a single PNG frame")
            # Flatten transparency so hidden pixels cannot reach the model.
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", image.size, "white")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            return canvas
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("Provide a valid PNG at the canvas dimensions") from exc


def _shape(stroke):
    points = [tuple(p) for p in stroke.points]
    if stroke.tool == "pen":
        return points
    if len(points) != 2:
        raise ValueError("Use start and end points for a shape")
    (x, y), (u, v) = points
    if stroke.tool == "box":
        return [(x, y), (u, y), (u, v), (x, v), (x, y)]
    if stroke.tool == "oval":
        return [
            (
                (x + u + (u - x) * math.cos(i * math.pi / 48)) / 2,
                (y + v + (v - y) * math.sin(i * math.pi / 48)) / 2,
            )
            for i in range(97)
        ]
    return points


def _handle(folder):
    digest = sign(
        "sketch:" + folder.name + ":" + sha(folder / "ink.json") + ":" + sha(folder / "view.png")
    )
    return folder.name + "." + digest


def sketch_submit(request: SketchInput) -> dict[str, object]:
    """Save pen strokes in pixels from top left, optionally on a pinned CAD snapshot. Pass sketch to agent_session_start."""
    _pin(request)
    if sum(len(s.points) for s in request.strokes) > 16384:
        raise ValueError("Simplify the drawing to at most 16384 points")
    canvas = _background(request)
    draw = ImageDraw.Draw(canvas)
    for stroke in request.strokes:
        if any(x >= request.width or y >= request.height for x, y in stroke.points):
            raise ValueError("Draw inside the canvas")
        points = _shape(stroke)
        if all(p == points[0] for p in points):
            raise ValueError("Drag to make a line")
        if stroke.tool == "arrow":
            (x, y), (u, v) = points
            angle = math.atan2(v - y, u - x)
            for delta in (-0.52, 0.52):
                points.extend(
                    [(u - 24 * math.cos(angle + delta), v - 24 * math.sin(angle + delta)), (u, v)]
                )
        color = {"blue": "#115BE0", "red": "#E23A29", "green": "#00865F"}[stroke.color]
        if request.viewed_run:
            draw.line(points, fill="white", width=7, joint="curve")
        draw.line(points, fill=color, width=4, joint="curve")
    folder = outputs() / "desktop" / "sketches" / uuid4().hex
    folder.mkdir(mode=0o700, parents=True)
    save(folder, "ink.json", request.model_dump(exclude={"background_png"}))
    canvas.save(folder / "view.png")
    return {
        "sketch": _handle(folder),
        "mode": "markup" if request.viewed_run else "blank",
        "strokes": len(request.strokes),
    }


def reference(ctx):
    _pin(ctx)
    folder = outputs() / "desktop" / "sketches" / ctx.sketch.split(".")[0]
    if (
        not (folder / "ink.json").is_file()
        or not (folder / "view.png").is_file()
        or not secrets.compare_digest(ctx.sketch, _handle(folder))
    ):
        raise ValueError("Unknown or modified sketch")
    data = json.loads((folder / "ink.json").read_bytes())
    if (data["project"], data["branch"], data["base"]) != (ctx.project, ctx.branch, ctx.base):
        raise ValueError("Use the sketch in its original project and revision")
    return data, folder / "view.png"


def sketch_read(request: SketchRef) -> dict[str, object]:
    """Return the original vector reference. Set include_png to get the flattened image as base64."""
    data, image = reference(request)
    if request.include_png:
        data["png"] = base64.b64encode(image.read_bytes()).decode("ascii")
    return data


def profile_command(ctx, width_mm, thickness_mm):
    if not ctx.sketch or ctx.base:
        raise ValueError(
            "Use a blank sketch in a new design. Edit existing CAD with change_preview."
        )
    data, _ = reference(ctx)
    if data["viewed_run"]:
        raise ValueError("Markup describes changes to the model, not an extrusion")
    loops = []
    for entry in data["strokes"]:
        stroke = Ink.model_validate(entry)
        points = _shape(stroke)
        if stroke.tool in ("arrow", "line") or math.dist(points[0], points[-1]) > 12:
            raise ValueError(
                "Use closed contours for tracing or model the intent with change_preview"
            )
        loops.append([list(p) for p in points])
    return prepare_image(
        ImagePreview(
            project=ctx.project,
            branch=ctx.branch,
            key="ink-" + uuid4().hex,
            width_mm=width_mm,
            thickness_mm=thickness_mm,
            drawing=Drawing(width=data["width"], height=data["height"], loops=loops),
        )
    )


class SketchTurn(WorkflowProject):
    base: Sha | None = None
    sketch: Handle
    text: str = Field(min_length=1, max_length=4000)
    continuation: Handle | None = None
    answer_question: str | None = Field(default=None, min_length=1, max_length=280)
    option: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{32}$",
        description="Select a preview from the preceding turn if it returned multiple options.",
    )


def _token(folder):
    return (
        folder.name + "." + sign("sketch-turn:" + folder.name + ":" + sha(folder / "dialogue.json"))
    )


def sketch_chat(request: SketchTurn) -> dict[str, object]:
    """Send a sketch to local ChatGPT via Codex. Continue with the returned token, echoing question.prompt to answer. Never commits."""
    import subprocess
    import sys

    from .chat_tools import turn_path
    from .design_workflow import workflow_read

    ink, _ = reference(request)
    project = WorkflowProject(project=request.project, branch=request.branch)
    turn = uuid4().hex
    context = {
        **project.model_dump(),
        "base": request.base,
        "sketch": request.sketch,
        "viewed_run": ink["viewed_run"],
    }
    history = []
    candidate = None
    if request.continuation:
        prior = turn_path(request.continuation.split(".")[0])
        if not (prior / "dialogue.json").is_file() or not secrets.compare_digest(
            request.continuation, _token(prior)
        ):
            raise ValueError("Unknown or changed sketch conversation")
        dialogue = json.loads((prior / "dialogue.json").read_bytes())
        if dialogue["sketch"] != request.sketch:
            raise ValueError("Continue the same sketch")
        history = dialogue["history"]
        choices = dialogue["candidates"]
        if choices or request.option:
            choice = request.option or (next(iter(choices)) if len(choices) == 1 else None)
            if choice not in choices:
                raise ValueError("Select a preview from the preceding sketch turn")
            candidate = choices[choice]
            context["viewed_run"] = choice
        if request.answer_question and request.answer_question != dialogue["question"]:
            raise ValueError("Answer the question from this sketch turn")
    elif request.answer_question or request.option:
        raise ValueError("Include the continuation from the preceding sketch turn")
    if (
        request.answer_question
        and (workflow_read(project).get("decision") or {}).get("prompt") != request.answer_question
    ):
        raise ValueError("The current design question changed")
    payload = {
        "action": "prompt",
        "provider": "codex",
        "turn": turn,
        "context": context,
        "history": history,
        "text": request.text,
        "answer_question": request.answer_question,
        "candidate": candidate,
    }
    command = [sys.executable, "-m", "mccad.desktop_chat"]
    if executable := os.environ.get("MCCAD_EXECUTABLE"):
        command = [executable, "--chat"]
    try:
        completed = subprocess.run(
            command,
            check=False,
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            timeout=1200,
            capture_output=True,
            env=dict(os.environ) | {"MCCAD_OUT": str(outputs())},
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Sketch chat exceeded the turn time limit") from exc
    events = [json.loads(line) for line in completed.stdout.splitlines()]
    if error := next((e["text"] for e in events if e["event"] == "error"), None):
        raise ValueError(error)
    if completed.returncode or not events or events[-1]["event"] != "done":
        raise ValueError("Sketch chat did not complete")
    folder = turn_path(turn)
    options = [json.loads(p.read_bytes()) for p in sorted(folder.glob("option-*.json"))]
    question = workflow_read(project).get("decision")
    reply = " ".join(e["text"] for e in events if e["event"] == "delta")
    history.extend(
        [
            {"role": "user", "content": request.text[:800]},
            {
                "role": "assistant",
                "content": ((question["prompt"] + " " if question else "") + reply)[:800],
            },
        ]
    )
    choices = {
        o["id"]: {"option": o["id"], "revision": o["revision"], "turn": turn} for o in options
    }
    if not choices and candidate:
        choices[candidate["option"]] = candidate
    save(
        folder,
        "dialogue.json",
        {
            "history": history[-6:],
            "sketch": request.sketch,
            "candidates": choices,
            "question": question["prompt"] if question else None,
        },
    )
    return {
        "continuation": _token(folder),
        "text": reply,
        "options": options,
        "question": question,
        "iterations": [e["checkpoint"] for e in events if e.get("checkpoint")],
        "applied": False,
    }

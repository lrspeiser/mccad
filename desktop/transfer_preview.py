"""Operator-launched MCP transfer between trusted local Outpace workspaces.

Run with python -m desktop.transfer_preview PLAN.json. Only a fixed, new,
preview-only project is supported. Do not point it at untrusted downloads.
The operator fixes both directories, the project and scope before starting.
No arbitrary path tools or changes to the production agent's permissions.
"""

import argparse
import hashlib
import json
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from mccad.api import PROJECT_ROOT
from mccad.chat_iterations import Token
from mccad.design_review import local_handle
from mccad.design_workflow import FORMATS, WorkflowProject, empty, store
from mccad.packages import sha, verified_manifest
from mccad.project_chat import ProjectChatList, list_project_chats
from mccad.revisions import ledger
from mccad.sketch_chat import SketchRef, _handle, reference
from mccad.validation import Strict


class Study(Strict):
    run: Token
    title: str = Field(min_length=1, max_length=100)
    note: str = Field(max_length=600)


class Plan(WorkflowProject):
    source: Path
    destination: Path
    title: str = Field(min_length=1, max_length=100)
    selected: Token
    studies: list[Study] = Field(default_factory=list, max_length=8)
    summary: str = Field(default="", max_length=1200)


@contextmanager
def workspace(path):
    token = PROJECT_ROOT.set(path)
    try:
        yield
    finally:
        PROJECT_ROOT.reset(token)


def require(test, message):
    if not test:
        raise ValueError(message)


def load(path):
    require(not path.is_symlink() and path.is_file(), "Expected a local data file")
    return json.loads(path.read_bytes())


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))


def run_id(value):
    require(
        isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value), "Invalid run identifier"
    )
    return value


def copy_project(plan, apply=False):
    source = plan.source.resolve(strict=True)
    dest = plan.destination.resolve(strict=True)
    require(
        source.is_dir()
        and dest.is_dir()
        and not (source == dest or dest in source.parents or source in dest.parents),
        "Choose separate workspace folders",
    )
    key = WorkflowProject(project=plan.project, branch=plan.branch)
    with tempfile.TemporaryDirectory(dir=dest, prefix=".local-preview-") as temp:
        stage = Path(temp)
        with workspace(source):
            report, state, links = prepare(plan, key, source, stage)
        with workspace(dest):
            install(plan, key, dest, stage, state, links, apply)
        return dict(report, installed=apply)


def stage_extras(key, chat, previews, folder, stage):
    """Only transfer markup and outputs named by a verified project conversation."""
    pins = chat.get("pinnedSketches") or {}
    sketches = set(pins.values())
    exports = {}
    for message in chat["messages"]:
        if handle := message.get("sketch"):
            sketches.add(handle)
        if item := message.get("manufacturing"):
            run = run_id(item["run"])
            require(
                run in previews
                and item["revision"] == load(stage / "v2" / run / "manifest.json")["revision"],
                "Export belongs to a different preview",
            )
            group = run_id(item["folder"])
            for entry in item["files"]:
                name = entry["filename"]
                require(
                    name
                    and Path(name).name == name
                    and name not in {".", ".."}
                    and "\\" not in name,
                    "Unexpected export name",
                )
                rel = Path("manufacturing") / group / name
                path = folder / rel
                require(path.resolve() == path and path.is_file(), "Expected a local export")
                dest = stage / "desktop" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if rel not in exports:
                    shutil.copy2(path, dest)
                require(
                    dest.stat().st_size == entry["bytes"] and sha(dest) == entry["sha256"],
                    "Export digest mismatch",
                )
                exports[rel] = entry["sha256"]
    for handle in sketches:
        request = SketchRef(project=key.project, branch=key.branch, sketch=handle)
        data, image = reference(request)
        require(
            not data.get("viewed_run") or data["viewed_run"] in previews, "Wrong sketch preview"
        )
        dest = stage / "desktop/sketches" / run_id(image.parent.name)
        dest.mkdir(parents=True)
        for src in (image, image.with_name("ink.json")):
            require(src.resolve() == src, "Expected a local drawing")
            shutil.copy2(src, dest / src.name)
        require(_handle(dest) == handle, "Drawing changed during transfer")
    return len(sketches), len(exports)


def bind_sketches(stage, chat_file):
    """The destination workspace signs its own references. No keys move."""
    handles = {p.name: _handle(p) for p in (stage / "desktop/sketches").glob("*")}
    if not handles:
        return

    def rebind(handle):
        return handles[handle.split(".")[0]]

    chat = load(chat_file)
    for message in chat["messages"]:
        if message.get("sketch"):
            message["sketch"] = rebind(message["sketch"])
    if pins := chat.get("pinnedSketches"):
        chat["pinnedSketches"] = {topic: rebind(handle) for topic, handle in pins.items()}
    dump(chat_file, chat)
    for file in (stage / "desktop/chats").glob("*/context.json"):
        context = load(file)
        if context.get("sketch"):
            context["sketch"] = rebind(context["sketch"])
            dump(file, context)


def prepare(plan, key, source, stage):
    folder = source / "desktop"
    project, branch = key.project, key.branch
    chat_file = Path("desktop/conversations") / project / (branch + ".json")
    original = source / chat_file
    chat = load(original)
    digest = sha(original)
    require(
        chat["project"] == project
        and chat.get("branch", "main") == branch
        and not chat.get("revision")
        and not chat.get("pending")
        and not chat.get("designLink"),
        "Use an idle, standalone, preview-only chat",
    )
    require(
        any(
            r["project"] == project and r["branch"] == branch
            for r in list_project_chats(ProjectChatList(limit=100))["projects"]
        ),
        "Source design is hidden or missing",
    )
    with ledger() as db:
        require(
            not db.execute("select 1 from revisions where project=?", (project,)).fetchone(),
            "Use project bundles for committed history",
        )
    with store(key) as state:
        require(state["project"] == project and state["branch"] == branch, "Workflow mismatch")
    messages = chat["messages"]
    previews = {run_id(o["id"]) for o in chat.get("options", [])}
    previews.update(run_id(m["iteration"]["id"]) for m in messages if m.get("iteration"))
    # After a follow-up, only the latest choices remain in chat.options.
    # Earlier versions still have signed option receipts and message links.
    linked_runs = {run_id(m["cadRun"]) for m in messages if m.get("cadRun")}
    require(
        plan.selected in previews and plan.selected == chat["viewedRun"],
        "Check the active CAD version",
    )
    version = stage / "v2"
    version.mkdir()
    receipts = {}
    motions = {}
    turns = {run_id(chat[k]) for k in ("turn", "optionsTurn") if chat.get(k)}
    for location in (folder / "chats").glob("*/context.json"):
        context = load(location)
        if (context.get("project"), context.get("branch", "main")) == (project, branch):
            turns.add(run_id(location.parent.name))
    for turn in turns:
        src = folder / "chats" / turn
        data = load(src / "context.json")
        require(
            (data["project"], data.get("branch", "main")) == (project, branch),
            "Wrong conversation owner",
        )
        out = stage / "desktop/chats" / turn
        out.mkdir(parents=True)
        for file in src.glob("*.json"):
            # A machine-local agent session is not a transferable credential.
            if file.name == "agent-session.json":
                continue
            obj = load(file)
            if file.name.startswith(("option-", "iteration-")):
                run = run_id(obj["id"])
                if run in linked_runs and file.name.startswith("option-"):
                    previews.add(run)
                require(
                    run in previews and run == file.stem.split("-", 1)[1],
                    "Unexpected chat artifact",
                )
                root, manifest, *_ = verified_manifest(obj["handle"])
                require(
                    root == source / "v2" / run
                    and manifest["status"] == "preview"
                    and manifest["project"] == project
                    and manifest.get("branch", "main") == branch,
                    "Incorrect preview owner",
                )
                receipts[run] = (file.relative_to(source), sha(root / "manifest.json"))
            shutil.copy2(file, out / file.name)
    require(previews == set(receipts), "The conversation is missing a preview receipt")
    for file in (source / "v2").glob("*/manifest.json"):
        if file.parent.name not in previews:
            m = load(file)
            if m.get("status") != "preview_motion" or m.get("selected") not in previews:
                continue
            require(
                (m.get("project"), m.get("branch", "main")) == (project, branch),
                "Motion owner changed",
            )
            selection = load(source / "v2" / m["selected"] / "manifest.json")
            require(
                m["revision"] == selection["revision"]
                and m["step_sha256"]
                == selection["sha256"]["assembly.step"]
                == m["sha256"]["assembly.step"],
                "Motion belongs to another STEP",
            )
            motions[file.parent.name] = m
    for run in sorted(previews | motions.keys()):
        run_id(run)
        root = source / "v2" / run
        manifest = load(root / "manifest.json")
        require(manifest["run"] == run, "Mismatched result directory")
        dest = version / run
        dest.mkdir()
        for name, h in manifest["sha256"].items():
            require(
                name == Path(name).name
                and name not in {".", "..", "manifest.json"}
                and not (root / name).is_symlink(),
                "Invalid result entry",
            )
            shutil.copy2(root / name, dest / name)
            require(sha(dest / name) == h, "Result digest mismatch")
        shutil.copy2(root / "manifest.json", dest / "manifest.json")
        require(load(dest / "manifest.json") == manifest, "Manifest changed")
    for attachment in state["attachments"]:
        fid = attachment["id"]
        ext = attachment["extension"]
        require(re.fullmatch("[0-9a-f]{64}", fid) and ext in FORMATS, "Invalid document reference")
        for suffix, h in [(ext, fid), (".pages.json", attachment.get("index_sha256"))]:
            if not h:
                continue
            file = Path("workflow-files") / (fid + suffix)
            (stage / file).parent.mkdir(exist_ok=True)
            shutil.copy2(source / file, stage / file)
            require(sha(stage / file) == h, "Reference digest mismatch")
    scope = hashlib.sha256(f"{project}/{branch}".encode()).hexdigest()
    for item in [
        Path("briefs") / project / (branch + ".md"),
        Path("panel-activity") / (scope + ".json"),
        Path("panel-activity") / (scope + ".results"),
    ]:
        path = folder / item
        if path.exists():
            to = stage / "desktop" / item
            to.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file():
                shutil.copy2(path, to)
            else:
                to.mkdir()
                for f in path.glob("*.json"):
                    shutil.copy2(f, to / f.name)
    for f in (folder / "traces").glob("*.jsonl"):
        raw = f.read_bytes()
        if project.encode() in raw and any(t.encode() in raw for t in turns):
            run_id(f.stem)
            (stage / "desktop/traces").mkdir(exist_ok=True)
            shutil.copy2(f, stage / "desktop/traces" / f.name)
    if chat.get("traceID"):
        require(
            (stage / "desktop/traces" / (run_id(chat["traceID"]) + ".jsonl")).is_file(),
            "Trace is missing",
        )
    # Keep original messages and the selected preview. A local user's first
    # visit to the transferred guide starts on the first illustrated page.
    old_count = len(messages)
    chat.pop("agentLink", None)
    chat.update(title=plan.title, lastTopic="design")
    for message in messages:
        if message.get("guideReady"):
            message.pop("guidePosition", None)
    for study in plan.studies:
        m = motions[study.run]
        require(m["selected"] == plan.selected, "Choose a study of this version")
        motion = m["motion"]
        witness = motion.get("witness") or {}
        text = study.title + "\n" + study.note
        item = {
            "role": "assistant",
            "topic": "simulate",
            "cadRun": plan.selected,
            "text": text,
            "recorded_at": time.time(),
            "resultTitle": "Simulation review",
        }
        if witness.get("section") == "witness.svg":
            svg = (version / study.run / "witness.svg").read_text()
            # Only a fixed, local Outpace section. No links or scripts.
            require(
                len(svg) < 47000
                and not re.search(
                    r"<(?!/?(?:svg|rect|circle|g|path|text)\b)|\bon\w+\s*=|href\s*=|url\s*\(",
                    svg,
                    re.IGNORECASE,
                ),
                "Unsupported section",
            )
            item["visual"] = (
                "<style>body{background:#0e1a20;margin:0}svg{width:100%;height:99vh}</style>" + svg
            )
        messages.append(item)
    if plan.summary:
        messages.append(
            {
                "role": "assistant",
                "topic": "design",
                "cadRun": plan.selected,
                "text": plan.summary,
                "recorded_at": time.time(),
                "resultTitle": "Transferred study",
            }
        )
    (stage / chat_file).parent.mkdir(parents=True)
    dump(stage / chat_file, chat)
    require(sha(original) == digest, "Source chat changed during transfer")
    drawings, exports = stage_extras(key, chat, previews, folder, stage)
    guide = state.get("make_guides", {}).get(plan.selected, {})
    return (
        {
            "project": project,
            "original_messages": old_count,
            "visible_messages": len(messages),
            "previews": len(previews),
            "drawings": drawings,
            "exports": exports,
            "motions": len(motions),
            "studies": len(plan.studies),
            "pages": len(guide.get("guide", {}).get("steps", [])),
            "files": len(state["attachments"]),
        },
        state,
        receipts,
    )


def install(plan, key, dest, stage, state, links, apply):
    project = key.project
    require(
        not (dest / "desktop/conversations" / project).exists(),
        "Destination already contains this project",
    )
    old = dest / "desktop/chat-history.json"
    require(
        not old.is_file() or load(old).get("project") != project, "This project is already active"
    )
    doc = dest / "desktop/file-trash.json"
    if doc.exists():
        require(
            not any(
                i.get("id", "").startswith("design/" + project + "/")
                for i in load(doc).get("entries", [])
            ),
            "Existing project is in Trash",
        )
    with ledger() as db:
        require(
            not db.execute("select 1 from revisions where project=?", (project,)).fetchone(),
            "Existing CAD history",
        )
    chat = Path("desktop/conversations") / project
    entries = [
        p.relative_to(stage)
        for name in [
            "v2",
            "workflow-files",
            "desktop/chats",
            "desktop/traces",
            "desktop/briefs",
            "desktop/panel-activity",
            "desktop/sketches",
            "desktop/manufacturing",
        ]
        for p in (stage / name).glob("*")
    ]
    entries.append(chat)

    def targets():
        for rel in entries:
            target = dest / rel
            require(target.resolve() == target, "Unexpected destination link")
            if (
                target.exists()
                and rel.parts[0] == "workflow-files"
                and sha(target) == sha(stage / rel)
            ):
                continue
            require(not target.exists(), "A destination file or run already exists")
            yield rel

    list(targets())
    with store(key) as existing:
        require(existing == empty(key), "Existing workflow")
    if not apply:
        return
    bind_sketches(stage, stage / chat / (key.branch + ".json"))
    moved = []
    try:
        with store(key, write=True) as row:
            require(row == empty(key), "Workflow changed")
            row.update(state)
            for rel in targets():
                # Visible conversation is published last, after checking the data.
                if rel == chat:
                    for run, (file, digest) in links.items():
                        require(
                            sha(dest / "v2" / run / "manifest.json") == digest, "Preview changed"
                        )
                        result = load(dest / file)
                        result["handle"] = local_handle(run)
                        verified_manifest(result["handle"])
                        dump(dest / file, result)
                (dest / rel).parent.mkdir(parents=True, exist_ok=True)
                (stage / rel).rename(dest / rel)
                moved.append(rel)
    except BaseException:
        for rel in reversed(moved):
            (dest / rel).rename(stage / rel)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    plan = Plan.model_validate_json(parser.parse_args().plan.read_bytes())
    server = FastMCP("Outpace local preview transfer")

    @server.tool()
    def check_transfer() -> dict:
        """Check the fixed source, CAD receipts, motion and conflicts without installing."""
        return copy_project(plan)

    @server.tool()
    def transfer_preview(confirm: bool) -> dict:
        """Import the preconfigured preview once while the destination app is closed."""
        require(confirm, "Explicit confirmation required")
        return copy_project(plan, apply=True)

    server.run()


if __name__ == "__main__":
    main()

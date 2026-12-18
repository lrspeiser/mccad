"""Opt-in, local MCP handoff for a trusted Outpace draft between workspaces.

The operator pins the source, destination and conversation at launch. No tool
argument can select a directory. Neither workspace's signing key is exported.
"""

import argparse
import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp.server.fastmcp import FastMCP

from .api import PROJECT_ROOT, outputs
from .chat_iterations import Candidate, read_candidate
from .chat_tools import Context, turn_path
from .delivery import copy_checked
from .design_workflow import WorkflowProject, empty, store, workflow_read
from .packages import save, sha, verified_manifest
from .project_chat import ProjectChatRead, saved_project_chat
from .project_parts import result_parts
from .revisions import Conflict, ledger, sign


@contextmanager
def workspace(root):
    token = PROJECT_ROOT.set(root)
    try:
        yield
    finally:
        PROJECT_ROOT.reset(token)


def source_turn(folder, key):
    if folder.is_symlink() or (folder / "context.json").is_symlink():
        raise ValueError("Choose a local draft")
    context = Context.model_validate_json((folder / "context.json").read_bytes())
    if (
        (context.project, context.branch, context.base) != (key.project, key.branch, None)
        or context.sketch
        or context.placement
    ):
        raise ValueError("Choose a self-contained new design")
    return context


def snapshot(key):
    chat = saved_project_chat(ProjectChatRead(**key.model_dump()))
    if not chat or (chat.get("project"), chat.get("branch") or "main") != (key.project, key.branch):
        raise ValueError("Open the draft in its source workspace first")
    doc = workflow_read(key)
    if any(
        chat.get(k) for k in ("revision", "applied", "pending", "sketch", "flowStudies")
    ) or not chat.get("options"):
        raise ValueError("Choose an idle, unapplied native draft with a preview")
    if doc["attachments"] or any(m.get("sketch") for m in chat["messages"]):
        raise ValueError(
            "Linked references, studies and sketches require a full workspace transfer"
        )
    turn = chat.get("optionsTurn") or chat["turn"]
    folder = turn_path(turn)
    source_turn(folder, key)
    # A Make turn can follow multiple previews. Use only runs explicitly linked to
    # this conversation. Receipts belong to their original turns, even after Make.
    entries = {
        ("iteration", m["iteration"]["id"]): m["iteration"]
        for m in chat["messages"]
        if m.get("iteration")
    }
    entries.update({("option", o["id"]): o for o in chat["options"]})
    for msg in chat["messages"]:
        if run := msg.get("cadRun"):
            entries.setdefault(("option", run), None)
    rows = []
    for (kind, run), row in entries.items():
        if not re.fullmatch("[a-f0-9]{32}", run):
            raise ValueError("Invalid preview")
        file = f"{kind}-{run}.json"
        paths = list(folder.parent.glob("*/" + file))
        if len(paths) != 1 or paths[0].is_symlink():
            raise ValueError("Missing or ambiguous CAD receipt")
        owner = turn_path(paths[0].parent.name)
        if kind == "option" and row and owner != folder:
            raise ValueError("Mismatched current CAD turn")
        context = source_turn(owner, key)
        receipt = json.loads((owner / file).read_bytes())
        root, manifest, _, digest = verified_manifest(receipt["handle"])
        if (
            manifest["run"],
            manifest.get("project"),
            manifest.get("branch", "main"),
            manifest.get("base"),
        ) != (run, key.project, key.branch, None):
            raise ValueError("Unrelated preview")
        if receipt["id"] != run:
            raise ValueError("Mismatched draft receipt")
        if kind == "option":
            read_candidate(
                context,
                turn_path,
                Candidate(turn=owner.name, option=run, revision=(row or receipt)["revision"]),
            )
        rows.append((file, receipt, root, manifest, digest, owner))
    return chat, doc, folder, rows


def details(snap):
    chat, doc, _folder, rows = snap
    options = []
    for name, receipt, root, m, digest, _ in rows:
        if name.startswith("option-"):
            parts = result_parts(root, m, False)
            options.append(
                {
                    "run": m["run"],
                    "label": receipt["label"],
                    "solids": m.get("solids"),
                    "ready": receipt.get("ready"),
                    "parts": parts["items"],
                    "manifest_sha256": digest,
                }
            )
    return {
        "project": chat["project"],
        "title": chat.get("title"),
        "messages": len(chat["messages"]),
        "version": doc["version"],
        "iterations": len(rows) - len(options),
        "options": options,
        "statuses": sorted({row[3]["status"] for row in rows}),
    }


def publish(key, source, expected_run, expected_version, expected_messages):
    dest = outputs()
    with workspace(source):
        snap = snapshot(key)
        chat, doc, folder, rows = snap
        if (doc["version"], len(chat["messages"])) != (expected_version, expected_messages):
            raise Conflict("Draft changed. Inspect it again.")
        if expected_run not in {item["id"] for item in chat["options"]}:
            raise Conflict("Choose a current preview")
        if any(m["status"] != "preview" for _, _, _, m, _, _ in rows):
            raise ValueError("Only native previews can be transferred")
    # A handoff must never resurrect a deleted project or merge unrelated history.
    desktop = dest / "desktop"
    target = desktop / "conversations" / key.project / f"{key.branch}.json"
    trash = desktop / "file-trash.json"
    if trash.exists() and any(
        e["id"] == f"design/{key.project}/{key.branch}"
        for e in json.loads(trash.read_bytes())["entries"]
    ):
        raise Conflict("Destination has a project in Trash")
    if target.exists() or saved_project_chat(ProjectChatRead(**key.model_dump())):
        raise Conflict("Destination already has a conversation")
    with ledger() as db:
        if db.execute("SELECT 1 FROM revisions WHERE project=?", (key.project,)).fetchone():
            raise Conflict("Destination already has a native design")
    with TemporaryDirectory(dir=dest) as tmp:
        stage = Path(tmp)
        owners = {row[-1] for row in rows}
        if chat.get("turn"):
            latest = folder.parent / turn_path(chat["turn"]).name
            source_turn(latest, key)
            owners.add(latest)
        turns = stage / "turns"
        for owner in owners:
            turn = turns / owner.name
            turn.mkdir(parents=True)
            for name in (
                "context.json",
                "brief-scope.json",
                "brief-contract.json",
                "brief-contract-version.json",
            ):
                if (owner / name).is_file():
                    save(turn, name, json.loads((owner / name).read_bytes()))
        handles = {}
        for file, receipt, root, m, digest, owner in rows:
            run = receipt["id"]
            output = stage / run
            output.mkdir()
            for name in m["sha256"]:
                if (
                    Path(name).name != name
                    or name in {"..", ".", "manifest.json"}
                    or (root / name).is_symlink()
                ):
                    raise ValueError("Invalid artifact filename")
                copy_checked(root, m, name, output / name)
            shutil.copy2(root / "manifest.json", output / "manifest.json")
            if sha(output / "manifest.json") != digest:
                raise ValueError("Source changed while copying")
            # Only bind the exact verified source manifest to this Mac's destination key.
            handles[run] = run + "." + sign(run + ":" + digest)
            save(turns / owner.name, file, receipt | {"handle": handles[run]})
        with workspace(source):
            if (
                saved_project_chat(ProjectChatRead(**key.model_dump())) != chat
                or workflow_read(key) != doc
            ):
                raise Conflict("Source changed during handoff")
        for evidence in doc["evidence"].values():
            if evidence["run"] not in handles:
                raise ValueError("A linked model is outside this draft")
            evidence["handle"] = handles[evidence["run"]]
        # Keep messages, never import a live agent session from another workspace.
        copied = {
            k: v for k, v in chat.items() if k not in ("agentLink", "composerText", "topicDrafts")
        }
        save(stage, "chat.json", copied | {"viewedRun": expected_run})
        final_turn = turn_path(folder.name)
        final_turn.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        created = []
        try:
            with store(key, write=True) as current:
                if current != empty(key):
                    raise Conflict("Destination already has design notes")
                transfers = [(stage / run, dest / "v2" / run) for run in handles]
                transfers.extend((turns / owner.name, turn_path(owner.name)) for owner in owners)
                for source_dir, directory in transfers:
                    directory.mkdir(mode=0o700)
                    created.append(directory)
                    for path in sorted(
                        source_dir.iterdir(), key=lambda p: p.name == "manifest.json"
                    ):
                        os.link(path, directory / path.name)
                for handle in handles.values():
                    verified_manifest(handle)
                read_candidate(
                    Context.model_validate_json(
                        (turns / folder.name / "context.json").read_bytes()
                    ),
                    turn_path,
                    Candidate(
                        turn=folder.name,
                        option=expected_run,
                        revision=next(
                            o["revision"] for o in chat["options"] if o["id"] == expected_run
                        ),
                    ),
                )
                current.update(doc)
                os.link(stage / "chat.json", target)
        except BaseException:
            if target.exists() and target.samefile(stage / "chat.json"):
                target.unlink()
            for directory in created:
                shutil.rmtree(directory)
            raise
        (desktop / "agent-arrival").touch()
        return {
            "project": key.project,
            "branch": key.branch,
            "title": chat.get("title"),
            "handle": handles[expected_run],
            "messages": len(chat["messages"]),
            "runs": len(handles),
            "applied": False,
        }


def local_server(source, destination, key):
    if source == destination or not source.is_dir() or not destination.is_dir():
        raise ValueError("Use distinct, existing local workspaces")
    server = FastMCP("Outpace local draft handoff")

    @server.tool()
    def inspect_draft() -> dict[str, object]:
        """Inspect the pinned draft and its part assignments without saving it."""
        with workspace(source):
            return details(snapshot(key))

    @server.tool()
    def add_to_files(
        expected_run: str, expected_version: int, expected_messages: int
    ) -> dict[str, object]:
        """Copy this local draft into Files without changing the active design or applying geometry."""
        with workspace(destination):
            return publish(key, source, expected_run, expected_version, expected_messages)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    server = local_server(
        args.source.resolve(), args.destination.resolve(), WorkflowProject(project=args.project)
    )
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

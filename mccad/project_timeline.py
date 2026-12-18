"""Join the project conversation, workflow events, checked CAD and revision ledger."""

import json
import re
from pathlib import Path

from .api import outputs
from .design_workflow import WorkflowProject, workflow_read
from .project_chat import ProjectChatLocation, saved_project_chat
from .project_history import RevisionList, history
from .revisions import Missing

RUN = re.compile(r"[0-9a-f]{32}")
VIEW_FILES = {"robot.glb", "assembly.glb", "single.glb", "original.glb"}


class ProjectTimeline(ProjectChatLocation):
    """Read a page of project history, most recent steps first."""


def read_object(path):
    try:
        if path.stat().st_size > 4 * 1024 * 1024:
            return {}
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def revision_chain(request):
    page_args = {"project": request.project, "branch": request.branch, "limit": 100}
    try:
        page = history(RevisionList(**page_args))
    except Missing:
        return None, []
    current = page["revision"]
    rows = list(page["history"])
    while cursor := page["next_before"]:
        page = history(RevisionList(**page_args, revision=current, before=cursor))
        rows.extend(page["history"])
    return current, rows


def result_steps(workspace: Path, request):
    runs = {}
    for directory in (workspace / "v2").glob("*"):
        run = directory.name
        if not RUN.fullmatch(run):
            continue
        index = directory / "manifest.json"
        manifest = read_object(index)
        if manifest.get("run") != run:
            continue
        if manifest.get("branch", "main") != request.branch:
            continue
        files = manifest.get("sha256", {})
        if not VIEW_FILES.intersection(files):
            continue
        provenance = (
            read_object(directory / "provenance.json") if "provenance.json" in files else {}
        )
        if (provenance.get("project") or manifest.get("project")) != request.project:
            continue
        try:
            recorded_at = index.stat().st_mtime
        except OSError:
            continue
        phase = manifest.get("iteration_phase")
        status = manifest.get("status")
        if status == "study_trial":
            # The signed study result pages its trials through study_results.
            continue
        issues = manifest.get("interference_count")
        kind = "checkpoint" if phase else "option" if status == "preview" else "result"
        revision = manifest.get("revision")
        title = manifest.get("label") or (
            status.replace("_", " ").title()
            if status not in {None, "preview", "exploratory"}
            else {"wireframe": "Wireframe", "placement": "Placement", "fit": "Fit check"}.get(
                phase, "CAD option" if kind == "option" else "CAD export"
            )
        )
        detail = (
            f"{issues} measured overlap(s)"
            if isinstance(issues, int) and (issues or phase == "fit")
            else None
        )
        runs[run] = {
            "id": f"run:{run}",
            "kind": kind,
            "title": title,
            "detail": detail,
            "run": run,
            "revision": revision,
            "phase": phase,
            "recorded_at": recorded_at,
            "native_export": status == "exploratory" and provenance.get("revision") == revision,
        }
    return runs


def project_timeline(request: ProjectTimeline):
    workspace = outputs()
    current, accepted = revision_chain(request)
    runs = result_steps(workspace, request)
    workflow = workflow_read(WorkflowProject(project=request.project, branch=request.branch))
    saved = saved_project_chat(request) or {}
    entries = list(workflow.get("steps", []))
    represented = set()
    for index, message in enumerate(saved.get("messages", [])):
        iteration = message.get("iteration") or {}
        run = iteration.get("id")
        detail = message.get("text", "")
        if run in runs:
            represented.add(run)
        if not detail.strip():
            continue
        entries.append(
            {
                "id": f"chat:{index}",
                "kind": "checkpoint" if iteration else "message",
                "title": iteration.get("label")
                or ("You" if message.get("role") == "user" else "Outpace"),
                "detail": detail,
                "run": run if run in runs else None,
                "phase": iteration.get("phase"),
                "recorded_at": message.get("recorded_at") or runs.get(run, {}).get("recorded_at"),
            }
        )
    for event in workflow.get("activity", []):
        run = event.get("run")
        # An external step linking an export remains separate from the accepted revision.
        if run in runs:
            represented.add(run)
        entries.append(
            {
                "id": f"activity:{event['id']}",
                "kind": "activity",
                "title": "External request" if event.get("kind") == "request" else "Agent activity",
                "detail": event["text"],
                "run": run if run in runs else None,
                "phase": runs.get(run, {}).get("phase"),
                "recorded_at": event.get("recorded_at") or runs.get(run, {}).get("recorded_at"),
            }
        )
    decisions = {(row["title"], row.get("detail")) for row in entries if row["kind"] == "decision"}
    for index, choice in enumerate(workflow.get("decision_answers", [])):
        if (choice["prompt"], choice["answer"]) not in decisions:
            entries.append(
                {
                    "id": f"legacy:decision:{index}",
                    "kind": "decision",
                    "title": choice["prompt"],
                    "detail": choice["answer"],
                }
            )
    snapshots = {}
    for row in sorted(runs.values(), key=lambda row: (row["recorded_at"], row["id"])):
        if row["native_export"] and row["revision"]:
            snapshots[row["revision"]] = row
        if row["run"] not in represented:
            entries.append(row)
    accepted_entries = []
    for row in accepted:
        revision = row["revision"]
        export = snapshots.get(revision, {})
        restored = row.get("restored_from")
        accepted_entries.append(
            {
                "id": f"revision:{revision}",
                "kind": "revision",
                "title": "Restored revision" if restored else "Accepted revision",
                "detail": (f"Restored from {restored[:8]}" if restored else row["title"]),
                "revision": revision,
                "run": export.get("run"),
                "recorded_at": export.get("recorded_at"),
            }
        )
    # An old conversation may lack timestamps. Keep its stored order and omit its date.
    ordered = accepted_entries + list(reversed(entries))
    ordered.sort(key=lambda row: row.get("recorded_at") or 0, reverse=True)
    end = request.offset + request.limit
    return {
        "project": request.project,
        "branch": request.branch,
        "head": current,
        "steps": ordered[request.offset : end],
        "next_offset": end if end < len(ordered) else None,
    }

"""Bounded, public activity for a single chat turn, live or replayed."""

import json
import re
import time
from datetime import datetime

from .api import outputs
from .project_chat import ProjectChatRead, saved_project_chat

MILESTONES = {
    "attached": "Attached the current design",
    "brief_updated": "Saved the brief",
    "questions": "Prepared a question",
    "iteration": "Created a CAD checkpoint",
    "option": "Created a preview",
    "goal": "Received study results",
    "accepted": "Applied the preview",
    "published": "Published design files",
}
PHASES = {
    "Building solids and checking overlaps",
    "Comparing machining drawings with STEP",
    "Reopening the full drivetrain STEP",
    "Checking vendor fit and exporting STEP",
    "Preparing the 3D view",
    "Preparing the assembly view",
    "Checking the design against the brief",
    "Applying the selected preview",
    "Building STEP and viewer files",
    "Reading the marked CAD view",
    "Reading your sketch",
}
TERMINAL = {"error": "failed", "cancelled": "stopped", "done": "done"}


class Activity:
    def __init__(self):
        self.steps = []
        self.pending = {}
        self.failed = {}
        self.awaiting_receipt = {}
        self.count = 0
        self.snapshot = {}
        self.dirty = False

    def add(self, row):
        event = row["event"]
        now = datetime.fromisoformat(row["time"]).timestamp()
        if event == "request":
            self.snapshot = {
                "started": now,
                "state": "running",
                "phase": "Starting",
                "steps": self.steps,
            }
        elif self.snapshot.get("state") != "running":
            return
        elif event == "model_usage":
            name = row.get("name")
            if not isinstance(name, str) or not re.fullmatch(r"Lead|Designer [1-3]", name):
                return
            numbers = row.get("counts", {})
            if not isinstance(numbers, dict) or not all(
                type(numbers.get(k)) is int and 0 <= numbers[k] < 10**11
                for k in ("input", "cached", "output", "write", "reasoning", "peak")
            ):
                return
            self.snapshot.setdefault("usage", {})[name] = {
                k: numbers[k] for k in ("input", "cached", "output", "write", "reasoning", "peak")
            }
        elif event == "design_worker":
            name, component, state = row.get("name"), row.get("component"), row.get("state")
            if not all(isinstance(x, str) for x in (name, component, state)):
                return
            if not re.fullmatch("Designer [1-3]", name) or not re.fullmatch(
                "[a-z][a-z0-9_]{1,20}", component
            ):
                return
            key = ("team", name)
            if state == "running" and key not in self.pending:
                label = name + " · " + component.replace("_", " ")
                self.pending[key] = [self.step(label, now, "running")]
            elif state in {"done", "stopped", "failed"} and key in self.pending:
                self.pending.pop(key)[0].update(state=state, finished=now)
            else:
                return
            self.snapshot["phase"] = next(
                (s["label"] for s in reversed(self.steps) if s["state"] == "running"),
                "Waiting for response",
            )
        elif event in {"tool_start", "tool_finish"}:
            from .chat_agent import DISCOVERY_LABELS, LABELS, PLACEMENT_LABELS
            from .codex_session import ACTIVITIES, AGENT_TOOLS

            tool = row.get("tool")
            key = (tool, row.get("call_id"))
            if event == "tool_start":
                label = (
                    LABELS
                    | PLACEMENT_LABELS
                    | DISCOVERY_LABELS
                    | AGENT_TOOLS
                    | {"codex_" + key: value for key, value in ACTIVITIES.items()}
                ).get(tool, "Outpace tool")
                self.pending.setdefault(key, []).append(self.step(label, now, "running"))
            else:
                state = "done" if row.get("outcome") == "completed" else "failed"
                if not self.pending.get(key):
                    return
                step = self.pending[key].pop(0)
                step.update(state=state, finished=now)
                if state == "failed" and row.get("reason"):
                    step["reason"] = row["reason"]
                    step["label"] += " · " + row["reason"]
                    self.failed[tool] = step
                elif state == "done" and tool in self.failed:
                    step["retry_of"] = self.failed[tool]["id"]
                    self.awaiting_receipt[key] = (self.failed.pop(tool), step)
                if not self.pending[key]:
                    del self.pending[key]
            self.snapshot["phase"] = next(
                (s["label"] for s in reversed(self.steps) if s["state"] == "running"),
                "Waiting for response",
            )
        elif event == "result_published":
            pair = self.awaiting_receipt.pop((row.get("tool"), row.get("call_id")), None)
            if pair:
                before, after = pair
                before["recovered_by"] = after["id"]
                before["label"] += " · published on retry"
        elif event == "status":
            text = row.get("text", "")
            if text in PHASES:
                self.snapshot["phase"] = text
            elif not self.pending and text in {
                "Waiting for model response",
                "ChatGPT · Reviewing CAD results",
                "Codex · Reviewing results",
            }:
                self.snapshot["phase"] = "Waiting for model"
            elif not self.pending and text.startswith("Starting "):
                self.snapshot["phase"] = "Starting model"
            else:
                return
        elif event in MILESTONES:
            self.step(MILESTONES[event], now, "done")["finished"] = now
        elif event in TERMINAL:
            state = TERMINAL[event]
            if self.pending and state == "done":
                state = "interrupted"
            for calls in self.pending.values():
                for item in calls:
                    item.update(state=state, finished=now)
            self.snapshot.update(state=state, finished=now, phase="")
        else:
            return
        self.snapshot.update(updated=now, count=self.count)
        self.dirty = True

    def step(self, label, now, state):
        self.count += 1
        item = {"id": self.count, "label": label, "state": state, "started": now}
        self.steps.append(item)
        if len(self.steps) > 256:
            self.steps.pop(0)
        return item


def read_progress(request):
    """Project scope is determined by saved chat, never by a client-supplied trace ID."""
    chat = saved_project_chat(ProjectChatRead(project=request.project, branch=request.branch)) or {}
    trace = chat.get("traceID")
    if not isinstance(trace, str) or not re.fullmatch("[a-f0-9]{32}", trace):
        return {"found": False}
    path = outputs() / "desktop" / "traces" / f"{trace}.jsonl"
    activity = Activity()
    try:
        if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
            return {"found": False}
        with path.open("rb") as log:
            for index, line in enumerate(log):
                if not line.endswith(b"\n"):
                    break
                row = json.loads(line)
                if not chat.get("turn") or row["turn"] != chat["turn"]:
                    return {"found": False}
                if index == 0:
                    if (row["event"], row.get("project"), row.get("branch")) != (
                        "request",
                        request.project,
                        request.branch,
                    ):
                        return {"found": False}
                elif row["event"] == "request":
                    return {"found": False}
                activity.add(row)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return {"found": False}
    data = activity.snapshot
    if not data:
        return {"found": False}
    if data["state"] == "running" and time.time() - data["updated"] > 1500:
        data.update(state="unknown", phase="No recent activity")
    return {"found": True, "activity": data}

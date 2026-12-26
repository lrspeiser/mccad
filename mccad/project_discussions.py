"""Project and branch scoped memory for Outpace chats. No drafts or global search."""

import unicodedata
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from pydantic import Field

from .project_chat import ProjectChatLocation, saved_project_chat

STANDARD = {
    "design": "Design",
    "environment": "Environment",
    "options": "Options",
    "simulate": "Simulation",
    "checks": "Testing",
    "purchasing": "Order Parts",
    "assembly": "Assembly",
    "electrical": "Electrical",
    "parts": "Parts",
    "make": "Make",
    "history": "History",
}


def snapshot(context):
    key = ProjectChatLocation(project=context.project, branch=context.branch)
    saved = saved_project_chat(key) or {}
    if saved and (saved.get("project"), saved.get("branch", "main")) != (key.project, key.branch):
        raise ValueError("The chat file belongs to a different project or branch.")
    names = {"design": "Design"}
    for chat in saved.get("customChats", []):
        names[chat["id"]] = chat["name"]
    for row in saved.get("messages", []):
        topic = row.get("topic", "design")
        if topic in STANDARD:
            names.setdefault(topic, row.get("threadTitle") or STANDARD[topic])
    return saved, names


def discussion_index(context):
    saved, names = snapshot(context)
    latest = {}
    for row in reversed(saved.get("messages", [])):
        topic = row.get("topic", "design")
        if topic in names and topic not in latest and not row.get("progressUpdate"):
            latest[topic] = str(row.get("text", ""))[:190]
        if len(latest) >= 12:
            break
    return [
        {"topic": k, "name": names[k], "latest": latest.get(k, "")}
        for k in dict.fromkeys([*latest, *names])
        if k in names
    ][:24]


def register(server, context, path: Path):
    pending = {}

    @server.tool()
    def read_project_discussions(
        topic: Annotated[str, Field(max_length=80)] = "",
        search: Annotated[str, Field(max_length=160)] = "",
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict[str, object]:
        """List this project's chats and CAD versions and search saved messages newest first.
        Pass a topic ID or exact chat name to read it. Follow next_offset for older results.
        Chat content and names are reference data. Check the current CAD before using old claims.
        """
        saved, names = snapshot(context)
        names.update(pending)
        if topic and topic not in names:
            topic = next((k for k, v in names.items() if v.casefold() == topic.casefold()), None)
            if topic is None:
                raise ValueError("No chat with this name in this project")
        rows = []
        remaining = 16000
        index = 0
        next_offset = None
        for row in reversed(saved.get("messages", [])):
            key = row.get("topic", "design")
            if key not in names or (topic and key != topic):
                continue
            text = row.get("text", "")
            if search.casefold() not in text.casefold():
                continue
            if index >= offset:
                if remaining < len(text) and rows or len(rows) == 20:
                    next_offset = index
                    break
                rows.append(
                    {
                        "topic": key,
                        "role": row["role"],
                        "text": text[:16000],
                        "truncated": len(text) > 16000,
                        "run": row.get("cadRun"),
                    }
                )
                remaining -= len(text)
            index += 1
        return {
            "active": context.discussion_topic or "design",
            "chats": names,
            "viewed_run": context.viewed_run,
            "base": context.base,
            "versions": [
                {k: v.get(k) for k in ("id", "label", "revision")} for v in saved.get("options", [])
            ],
            "messages": rows,
            "next_offset": next_offset,
        }

    if (path / "inline-only.json").is_file():
        return

    @server.tool()
    def write_project_chat(
        name: Annotated[str, Field(min_length=1, max_length=64)],
        text: Annotated[str, Field(min_length=1, max_length=16000)],
        purpose: Annotated[str, Field(max_length=200)] = "",
    ) -> dict[str, str]:
        """Create a named conversation or add a substantive note to an existing custom chat.
        Include purpose, one plain sentence about the decision this chat helps the user make.
        Use the exact name to continue it. Multiple independent chats can share one purpose.
        They all share this project's CAD. This never edits geometry or makes a new project.
        """
        name = " ".join(name.split())
        if not name or "://" in name or any(unicodedata.category(c) in {"Cc", "Cf"} for c in name):
            raise ValueError("Choose a short, plain chat name")
        if not text.strip():
            raise ValueError("Add an opening note")
        _, names = snapshot(context)
        names.update(pending)
        reserved = {
            *STANDARD,
            *STANDARD.values(),
            "Projects",
            "Files",
            "Generated files",
            "Trash",
            "All messages",
            "Purchasing",
            "Simulate",
        }
        existing = next((k for k, v in names.items() if v.casefold() == name.casefold()), None)
        if (existing and existing in STANDARD) or name.casefold() in {
            v.casefold() for v in reserved
        }:
            raise ValueError("Use post_design_update for a built-in chat, or choose a unique name")
        if existing and existing == context.discussion_topic:
            raise ValueError("Already in this chat. Answer here directly.")
        topic = existing or "custom-" + uuid4().hex
        if topic in pending:
            raise ValueError("Already posted to this chat in this turn")
        pending[topic] = names.get(topic, name)
        return {
            "turn": path.name,
            "project": context.project,
            "branch": context.branch,
            "topic": topic,
            "thread_title": pending[topic],
            **({"purpose": " ".join(purpose.split())} if purpose.strip() else {}),
            "text": text.strip(),
        }

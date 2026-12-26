import json
import time
from uuid import uuid4

import pytest
from pydantic import ValidationError

from mccad.desktop_chat import Prompt
from mccad.project_chat import ProjectChatRead, ProjectHandoff, project_handoff, read_project_chat


def test_large_paste():
    args = {"action": "prompt", "turn": uuid4().hex, "context": {"project": "lamp"}}
    text = "é\n" * 5333 + "A"
    assert Prompt(text=text, **args).text == text
    with pytest.raises(ValidationError):
        Prompt(text=text + "A", **args)


@pytest.fixture
def task(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    f = tmp_path / "desktop" / "conversations" / "lamp" / "proto.json"
    f.parent.mkdir(parents=True)
    req = ProjectHandoff(project="lamp", branch="proto", id=uuid4().hex)
    data = {
        "project": req.project,
        "branch": req.branch,
        "handoff": {
            "id": req.id,
            "created": time.time(),
            "topic": "custom-" + "1" * 32,
            "client": "Claude Code",
            "task": "Check the hinge.",
        },
        "messages": [{"role": "user", "text": "unrelated message"}],
        "composerText": "private draft",
    }
    f.write_text(json.dumps(data))
    return f, req


def test_handoff_isolation(task):
    _f, req = task
    info = project_handoff(req)
    assert info["task"] == "Check the hinge."
    assert "private draft" not in str(info) and "unrelated message" not in str(info)
    for change in [{"branch": "main"}, {"project": "other"}, {"id": uuid4().hex}]:
        with pytest.raises(ValueError, match="unavailable"):
            project_handoff(req.model_copy(update=change))
    post = req.model_copy(update={"reply": "Needs a longer screw."})
    assert project_handoff(post)["status"] == "posted"
    assert project_handoff(post)["status"] == "posted"
    assert "task" not in project_handoff(req)
    with pytest.raises(ValueError, match="different"):
        project_handoff(req.model_copy(update={"reply": "Replacement"}))
    rows = read_project_chat(
        ProjectChatRead(project="lamp", branch="proto", topic=info["topic"], include_activity=True)
    )
    assert [row["text"] for row in rows["messages"]] == [post.reply]


@pytest.mark.parametrize("reason", ["expired", "cancelled", "trash"])
def test_closed_handoff(task, reason, tmp_path):
    f, req = task
    data = json.loads(f.read_text())
    if reason == "expired":
        data["handoff"]["created"] -= 86500
    elif reason == "cancelled":
        del data["handoff"]
    else:
        (tmp_path / "desktop" / "file-trash.json").write_text(
            json.dumps({"entries": [{"id": "design/lamp/proto"}]})
        )
    f.write_text(json.dumps(data))
    for reply in [None, "Returned after closing."]:
        with pytest.raises(ValueError):
            project_handoff(req.model_copy(update={"reply": reply}))


def test_step_project_handoff(task, tmp_path):
    f, req = task
    data = json.loads(f.read_text())
    project = "step-" + uuid4().hex
    data.update(project=project, branch="main")
    folder = tmp_path / "placement-chats" / "desktop" / "conversations" / project
    folder.mkdir(parents=True)
    (folder / "main.json").write_text(json.dumps(data))
    handoff = req.model_copy(update={"project": project, "branch": "main"})
    assert project_handoff(handoff)["task"] == "Check the hinge."
    (tmp_path / "desktop" / "file-trash.json").write_text(
        json.dumps({"entries": [{"id": "step/" + project}]})
    )
    with pytest.raises(ValueError, match="Trash"):
        project_handoff(handoff.model_copy(update={"reply": "Result"}))


def test_unapproved_repository_is_not_available(task):
    import asyncio

    from mccad.handoff_session import tools_for

    _, request = task
    allowed = asyncio.run(tools_for(request).list_tools())
    assert [tool.name for tool in allowed] == ["project_handoff"]
    assert set(allowed[0].inputSchema["properties"]) == {"reply"}


def test_inventory_bound_to_exact_grant_and_revoked_on_post(task, monkeypatch):
    import asyncio

    from mccad import handoff_session

    f, request = task
    data = json.loads(f.read_text())
    data["handoff"]["repository"] = "example/fixture"
    f.write_text(json.dumps(data))
    called = []

    def summary(name):
        called.append(name)
        return {"tracked_files": 11}

    monkeypatch.setattr(handoff_session, "inventory", summary)
    server = handoff_session.tools_for(request)

    async def run():
        tools = {tool.name: tool for tool in await server.list_tools()}
        assert set(tools) == {"project_handoff", "github_inventory"}
        assert not tools["github_inventory"].inputSchema["properties"]
        result = await server.call_tool("github_inventory", {})
        assert "11" in str(result)
        await server.call_tool("project_handoff", {"reply": "The repository contains 11 files."})
        from mcp.server.fastmcp.exceptions import ToolError

        with pytest.raises(ToolError, match="closed"):
            await server.call_tool("github_inventory", {})

    asyncio.run(run())
    assert called == ["example/fixture"]


@pytest.mark.parametrize(
    "name",
    [
        "other.invalid/owner/repo",
        "example/..",
        "../repo",
        "org/repo?url=",
        "x/y@foo",
        "org/repo\n",
        "https://github.com/a/b",
    ],
)
def test_git_scope_rejects_untrusted_urls(name):
    from mccad.handoff_session import inventory

    with pytest.raises(ValueError):
        inventory(name)


@pytest.mark.parametrize("provider", ["Codex", "Claude Code"])
def test_handoff_launch_contains_no_task_text(task, monkeypatch, provider):
    from mccad import client_chat, codex_chat
    from mccad.handoff_session import connection, interactive_args

    _, request = task
    monkeypatch.setattr(client_chat, "locate", lambda name: name)
    monkeypatch.setattr(codex_chat, "codex_binary", lambda: "codex")
    monkeypatch.setenv("MCCAD_EXECUTABLE", "/Applications/Outpace.app/Contents/MacOS/McCAD")
    config = connection(request)
    args = interactive_args(provider, config)
    assert args[-2] == "--" and "project_handoff" in args[-1]
    assert request.id in str(args) and "Check the hinge" not in str(args)
    assert "private draft" not in str(args)
    assert not any("dangerously" in arg for arg in args)


@pytest.mark.parametrize("client", ["Codex", "Claude Code"])
def test_web_links_are_scoped_to_an_interactive_review(task, client, monkeypatch):
    from mccad.handoff_session import connection, interactive_args

    monkeypatch.setattr("mccad.codex_chat.codex_binary", lambda: "/test/codex")
    monkeypatch.setattr("mccad.client_chat.locate", lambda name: "/test/claude")
    f, request = task
    record = json.loads(f.read_text())
    url = "https://example.org/design/part"
    record["handoff"].update(
        linkReview=True, interactive=True, task="Make this " + url, client=client
    )
    f.write_text(json.dumps(record))
    result = project_handoff(request)
    assert result["link_review"] and "repository" not in result
    args = interactive_args(client, connection(request), link_review=result["link_review"])
    assert "read-only source review" in args[-1] and "project_handoff" in args[-1]
    assert url not in str(args)
    assert all("dangerously" not in arg for arg in args)
    assert (
        project_handoff(
            request.model_copy(update={"reply": "The source specifies a two-part hinge."})
        )["status"]
        == "posted"
    )
    assert "task" not in project_handoff(request)

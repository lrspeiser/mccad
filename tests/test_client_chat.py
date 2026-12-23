"""Chat provider routing, isolation, and project handoff without provider credentials."""

import asyncio
import json

import pytest
from test_first_run import check, prepare

from desktop.transfer_preview import workspace
from mccad import client_chat, first_run
from mccad.chat_tools import profile, turn_path
from mccad.design_workflow import (
    WorkflowActivity,
    WorkflowProject,
    workflow_activity,
    workflow_read,
)
from mccad.project_chat import ProjectChatRead, read_project_chat, shared_context


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_provider_must_answer_before_receipt(tmp_path, monkeypatch, provider):
    proof = prepare(tmp_path, provider)
    path = proof.parent / "connection-request.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "local": True}))
    calls = []

    async def verify(name):
        calls.append(name)
        if len(calls) == 1:
            raise ValueError("Sign in")

    monkeypatch.setattr(client_chat, "verify_client", verify)
    with pytest.raises(ValueError, match="selected"):
        check(tmp_path, next(iter(first_run.CLIENTS[provider])))
    with pytest.raises(ValueError, match="Sign in"):
        check(tmp_path, "Outpace Desktop")
    assert not proof.exists()
    assert check(tmp_path, "Outpace Desktop")["client"] == provider
    assert calls == [provider, provider]


def test_only_current_project_activity_shared(tmp_path):
    with workspace(tmp_path):
        p = WorkflowProject(project="view")
        for project, branch, text in [
            ("view", "main", "80 mm"),
            ("view", "other", "75 mm"),
            ("elsewhere", "main", "secret"),
        ]:
            workflow_activity(
                WorkflowActivity(project=project, branch=branch, kind="request", id="a", text=text)
            )
        assert shared_context(p, workflow_read(p)) == "user: 80 mm"
        chat = tmp_path / "desktop/conversations/view/main.json"
        chat.parent.mkdir(parents=True)
        chat.write_text(json.dumps({"project": "view", "branch": "main", "messages": []}))
        assert read_project_chat(ProjectChatRead(project="view"))["messages"] == []
        result = read_project_chat(ProjectChatRead(project="view", include_activity=True))
        assert [row["text"] for row in result["messages"]] == ["80 mm"]


def test_observe_mcp_without_sending_provider_private_output(tmp_path, monkeypatch):
    turn = "a" * 32
    with workspace(tmp_path):
        path = turn_path(turn)
        path.mkdir(parents=True)
        (path / "context.json").write_text('{"project":"view"}')
        monkeypatch.setenv("OUTPACE_CHAT_EVENTS", turn)
        asyncio.run(profile(path).call_tool("revision_read", {}))
        rows = [
            json.loads(file.read_bytes())[0]
            for file in sorted((path / "client-events").glob("*.json"))
        ]
        assert [r["event"] for r in rows] == ["tool_start", "status", "tool_finish"]
        assert rows[0]["call_id"] == rows[-1]["call_id"]
        assert rows[-1]["outcome"] == "completed"
    assert client_chat.response("claude", {"type": "assistant", "thinking": "private"}) is None
    assert client_chat.response("claude", {"type": "result", "result": "ok"}) == "ok"
    assert (
        client_chat.response(
            "gemini", {"event": "result", "result": {"status": "SUCCESS", "response": "ok"}}
        )
        == "ok"
    )
    assert (
        client_chat.response(
            "gemini", {"event": "step_update", "step_update": {"text_delta": "private"}}
        )
        is None
    )

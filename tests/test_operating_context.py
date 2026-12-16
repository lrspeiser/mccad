"""Discovery must be a real read-only MCP turn, even when a model tries to build."""

import asyncio
import json
from uuid import uuid4

import pytest

from mccad import chat_agent, chat_tools, desktop_chat
from mccad import operating_context as discovery


def scenario(**evidence):
    return {
        "job": "Carry supplies through the service entrance.",
        "steps": ["Load", "Cross the doorway", "Unload"],
        "scene": "clearance",
        "limits": [dict(label="Doorway", kind="height", condition="Measure when open", **evidence)],
        "question": "Must the cart use this entrance?",
        "choices": [
            {"label": "Yes", "consequence": "Limit the loaded height"},
            {"label": "No", "consequence": "Travel further"},
        ],
    }


def test_scoped_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    answer = []
    monkeypatch.setattr(
        desktop_chat, "emit", lambda event, **packet: answer.append((event, packet))
    )

    async def run_model(request, path, executable, emit, **kwargs):
        tools = chat_tools.profile(path)
        assert {t.name for t in await tools.list_tools()} == set(discovery.LABELS)
        prompt = chat_agent.instructions(request)
        assert "present_operating_context" in prompt and "design_optimize" not in prompt
        with pytest.raises(Exception, match="Unknown tool"):
            await tools.call_tool("design_optimize", {})
        await tools.call_tool("read_project_workflow", {})
        await tools.call_tool("present_operating_context", {"report": scenario(basis="unknown")})
        emit("delta", text="Generic duplicate reply")

    monkeypatch.setattr(desktop_chat, "codex_turn", run_model)
    request = desktop_chat.Prompt(
        action="prompt",
        text="I need to move supplies through a doorway",
        provider="codex",
        turn=uuid4().hex,
        context=chat_tools.Context(project="warehouse", goal_task="discover"),
    )
    asyncio.run(desktop_chat.run(request, None))
    card = next(data["report"] for name, data in answer if name == "operating_context")
    assert "mm" not in card["limits"][0]
    assert [data["text"] for name, data in answer if name == "delta"] == [card["question"]]
    assert not any(name in ("iteration", "goal", "option") for name, data in answer)
    assert "workflow" not in card


def test_evidence_verification(monkeypatch):
    source = "The doorway is 22.25 in tall."
    doc = {
        "brief_version": 4,
        "attachments": [
            {
                "id": "example",
                "media_type": "application/pdf",
                "filename": "manual.pdf",
                "pages": 2,
                "ocr_pages": [2],
            }
        ],
    }
    monkeypatch.setattr(discovery, "_read_pages", lambda f: ["Different page", source])
    data = scenario(basis="pdf", quote=source, attachment="example", page=2, dimension="22.25 in")
    report = discovery.Situation.model_validate(data)
    result = discovery.checked_report(report, doc, "")
    assert result["brief_version"] == 4
    row = result["limits"][0]
    assert row["mm"] == 565.15 and row["basis"] == "ocr" and row["filename"] == "manual.pdf"
    for key, value in [
        ("page", 1),
        ("attachment", "wrong"),
        ("dimension", "2.25 in"),
        ("dimension", "22.25 mm"),
    ]:
        variant = json.loads(json.dumps(data))
        variant["limits"][0][key] = value
        with pytest.raises(ValueError):
            discovery.checked_report(discovery.Situation.model_validate(variant), doc, "")
    user = discovery.Situation.model_validate(
        scenario(basis="user", quote=source, dimension="22.25 in")
    )
    assert discovery.checked_report(user, doc, source)["limits"][0]["mm"] == 565.15
    with pytest.raises(ValueError):
        discovery.checked_report(user, doc, "")
    with pytest.raises(ValueError):
        discovery.Situation.model_validate(scenario(basis="unknown", dimension="400 mm"))


def test_approved_decision_survives_followups():
    context = chat_tools.Context(
        project="cart", goal_task="compare", operating_choice="Use the loading dock"
    )
    req = desktop_chat.Prompt(
        action="prompt", text="Compare options", turn=uuid4().hex, context=context
    )
    assert "Use the loading dock" in chat_agent.instructions(req)


@pytest.mark.parametrize("change", ["choice", "another_edit", "reference"])
def test_choice_save_only_rebases_its_own_brief_edit(tmp_path, monkeypatch, change):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    events = []
    monkeypatch.setattr(desktop_chat, "emit", lambda name, **data: events.append((name, data)))

    async def run_model(request, path, executable, emit, **kwargs):
        server = chat_tools.profile(path)
        await server.call_tool("read_project_workflow", {})
        await server.call_tool("update_design_brief", {"markdown": "Ride through the entrance"})
        if change == "another_edit":
            await server.call_tool(
                "update_design_brief", {"markdown": "Also clear a second doorway"}
            )
        if change == "reference":
            from mccad.design_workflow import WorkflowProject, store

            with store(WorkflowProject(project="cart"), write=True) as doc:
                doc["attachments"] = [{"id": "new reference"}]
        emit("delta", text="Compared options")

    monkeypatch.setattr(desktop_chat, "codex_turn", run_model)
    request = desktop_chat.Prompt(
        action="prompt",
        text="Compare these routes",
        provider="codex",
        turn=uuid4().hex,
        context=chat_tools.Context(
            project="cart", goal_task="compare", operating_choice="Use the entrance"
        ),
    )
    asyncio.run(desktop_chat.run(request, None))
    receipts = [data for name, data in events if name == "operating_choice_saved"]
    assert receipts == ([{"previous": 0, "version": 1}] if change == "choice" else [])

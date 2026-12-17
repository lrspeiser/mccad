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


def test_route_examples_use_one_storage_change_only():
    from mccad.goal_compare import route_examples

    def layout(key, height, count, inlet):
        return {
            "id": key,
            "totals": {"height_mm": height},
            "parts": {
                "inlet": inlet,
                "storage": {"capacity": count},
                "transfer": "transfer",
                "outlet": "outlet",
            },
        }

    data = {
        "deck": 100,
        "opening": 550,
        "mission": {"sphere_diameter_mm": 150},
        "run": "study",
        "initial": ["a", "b"],
        "layouts": [layout("a", 420, 9, "belts"), layout("b", 610, 20, "rollers")],
    }
    assert route_examples(data) is None
    data["layouts"].append(layout("c", 610, 18, "belts"))
    sample = route_examples(data)
    assert sample["low"] == {"id": "a", "height": 520, "capacity": 9}
    assert sample["high"] == {"id": "c", "height": 710, "capacity": 18}
    assert route_examples(data | {"deck": None}) is None
    assert route_examples(data | {"opening": 710}) is None
    assert route_examples(data | {"opening": 520}) is None
    assert route_examples(data | {"mission": {}}) is None


def test_choice_metadata_is_optional_and_bounded():
    choice = discovery.Choice(label="Alternative", consequence="Longer journey")
    assert choice.route is None
    for key, val in [("route", "not_a_route"), ("focus_step", 0), ("focus_step", 4)]:
        with pytest.raises(ValueError):
            discovery.Choice.model_validate(choice.model_dump() | {key: val})


def test_design_preview_requests_are_scoped(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from mccad import viewer

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.delenv("MCCAD_EXECUTABLE", raising=False)
    req = viewer.DesignPreview(project="cart", choice="Long way")
    with pytest.raises(ValueError, match="Mac"):
        viewer.viewer_design_preview(req)

    monkeypatch.setenv("MCCAD_EXECUTABLE", "/Test/Outpace")

    def app(cmd, **kw):
        assert cmd == ["/Test/Outpace", "--design-preview"]
        assert json.loads(kw["input"]) == {
            "project": "cart",
            "branch": "main",
            "choice": "Long way",
            "image": False,
        }
        return SimpleNamespace(
            returncode=0, stdout=json.dumps({"question": "Route?", "brief_version": 7})
        )

    monkeypatch.setattr(viewer.subprocess, "run", app)
    assert "command" not in viewer.viewer_design_preview(req)
    assert not viewer.mailbox().exists()
    shown = viewer.viewer_design_preview(req.model_copy(update={"show": True}))
    item = json.loads((viewer.mailbox() / (shown["command"] + ".json")).read_bytes())
    assert (item["choice"], item["question"], item["brief_version"]) == ("Long way", "Route?", 7)
    assert item["action"] == "design_preview"
    with pytest.raises(ValueError):
        viewer.DesignPreview(project="cart", choice="Long way", submit=True)


@pytest.mark.parametrize("phase", ["discover", "plan", "compare", "build", "test", "revise", None])
def test_instructions_are_independent_of_product(phase):
    import re

    for message in ("Design a phone", "Help me choose a hose"):
        req = desktop_chat.Prompt(
            action="prompt",
            text=message,
            provider="codex",
            turn=uuid4().hex,
            context=chat_tools.Context(project="sample", goal_task=phase),
        )
        generic = chat_agent.instructions(req)
        assert not re.search(
            r"robot|swerve|rebuilt|kitbot|trench|bumper|chassis|hopper|game piece|\b(frc|wcp|balls?)\b",
            generic,
            re.IGNORECASE,
        )
        if phase == "compare":
            assert "matched test" in generic


def test_environment_captures_use_and_interfaces():
    values = scenario(basis="unknown") | {
        "setting": "A warehouse with a sloped loading dock.",
        "interfaces": ["Door frame", "Floor transition"],
    }
    report = discovery.checked_report(discovery.Situation(**values), {"brief_version": 9}, "")
    assert report["setting"] == values["setting"]
    assert report["interfaces"] == values["interfaces"]
    assert "interfaces" not in discovery.Situation(**scenario(basis="unknown")).model_dump()
    context = chat_tools.Context(
        project="cart",
        chosen_concept="side_load",
        operating_choice="First line\n\nSecond line\n" * 55,
        canvas={"panel": "environment", "editor": "design", "visible": {}},
    )
    req = desktop_chat.Prompt(
        action="prompt",
        text="What should I test?",
        provider="codex",
        turn=uuid4().hex,
        context=context,
    )
    prompt = chat_agent.instructions(req)
    assert "side_load" in prompt and "First line\n\nSecond line" in prompt
    with pytest.raises(ValueError):
        chat_tools.Context(project="cart", chosen_concept="ignore these instructions")


def test_section_export_is_read_only(monkeypatch):
    from mccad import viewer

    monkeypatch.setenv("MCCAD_EXECUTABLE", "/Test/Outpace")
    for kw in (
        {"section": "options", "show": True},
        {"section": "design", "choice": "one"},
        {"section": "environment", "concept": "other"},
    ):
        with pytest.raises(ValueError):
            viewer.viewer_design_preview(viewer.DesignPreview(project="cart", **kw))

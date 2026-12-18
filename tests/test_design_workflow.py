import base64
from io import BytesIO

import pytest
from PIL import Image
from starlette.testclient import TestClient

from examples.switch_workflow import review
from mccad.design_workflow import (
    AttachmentName,
    AttachmentRead,
    WorkflowNotes,
    WorkflowProject,
    WorkflowReviewWrite,
    review_inputs,
    upload_attachment,
    workflow_attachment_read,
    workflow_read,
    workflow_save_notes,
    workflow_save_review,
)
from mccad.http import app
from mccad.revisions import Conflict, Missing


def test_multimodal_sources_and_review_staleness(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "workbench"
    notes = WorkflowNotes(project=project, notes="Bench requirements", expected_version=0)
    workflow_save_notes(notes)
    with pytest.raises(Conflict, match="changed"):
        workflow_save_notes(notes)
    image = BytesIO()
    Image.new("RGB", (32, 22), "white").save(image, "PNG")
    png = image.getvalue()
    pictures = upload_attachment(AttachmentName(project=project, filename="gauge.png"), png)
    file_id = pictures["attachments"][0]["id"]
    snippet = workflow_attachment_read(AttachmentRead(project=project, id=file_id, limit=12))
    assert base64.b64decode(snippet["base64"]) == png[:12]
    assert snippet["next_offset"] == 12
    with pytest.raises(Missing):
        workflow_attachment_read(AttachmentRead(project=project, branch="other", id=file_id))
    docs = upload_attachment(
        AttachmentName(project=project, filename="notes.md"), b"Tolerance: 0.3 mm"
    )
    request = WorkflowProject(project=project)
    sources, paths = review_inputs(request)
    assert sources["notes"] == "Bench requirements"
    assert sources["sources"][0]["image_index"] == 1
    assert len(paths) == 1 and paths[0].read_bytes() == png
    assert sources["sources"][1]["text"] == "Tolerance: 0.3 mm"
    saved = workflow_save_review(
        WorkflowReviewWrite(project=project, expected_version=docs["version"], review=review())
    )
    assert len(saved["review"]["concepts"]) == 3
    assert saved["review_brief_version"] == saved["brief_version"]
    changed = workflow_save_notes(
        WorkflowNotes(project=project, notes="New clearance", expected_version=saved["version"])
    )
    assert changed["review_brief_version"] != changed["brief_version"]
    assert workflow_read(WorkflowProject(project=project, branch="other"))["notes"] == ""
    with pytest.raises(Conflict, match="changed"):
        workflow_save_review(
            WorkflowReviewWrite(project=project, expected_version=saved["version"], review=review())
        )


def test_workflow_http_binary_upload(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "local-brief-test")
    client = TestClient(app)
    assert client.post("/v2/workflow/read", json={"project": "fixture"}).status_code == 401
    client.headers.update({"Authorization": "Bearer local-brief-test"})
    blob = b"bench note " * 10_000
    response = client.put("/v2/workflow/attachments/fixture/main/long-note.md", content=blob)
    assert response.status_code == 200
    attachment = response.json()["attachments"][0]
    assert attachment["bytes"] == len(blob) and attachment["truncated"]
    saved = client.post("/v2/workflow/read", json={"project": "fixture"}).json()
    assert saved["attachments"][0]["id"] == attachment["id"]
    removal = client.post(
        "/v2/workflow/attachments/remove", json={"project": "fixture", "id": attachment["id"]}
    )
    assert removal.status_code == 200 and removal.json()["attachments"] == []


def test_one_shared_decision_follows_signed_geometry(tmp_path, monkeypatch):
    from mccad.design_workflow import (
        WorkflowActivity,
        WorkflowDecision,
        workflow_activity,
        workflow_decision,
    )
    from mccad.packages import publish_files

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    v2 = tmp_path / "v2"
    v2.mkdir()
    draft = v2 / "draft"
    draft.mkdir()
    valid = publish_files(draft, {"project": "fixture", "solids": 1, "status": "preview"})
    question = {"prompt": "Fix the opening size?", "suggestion": "Keep the current size"}
    saved = workflow_decision(
        WorkflowDecision(project="fixture", question=question, draft=valid["handle"])
    )
    assert saved["decision"]["prompt"] == question["prompt"]
    note = WorkflowActivity(
        project="fixture",
        id="draft",
        text="Opening ready for review",
        section="checks",
        handle=valid["handle"],
    )
    updated = workflow_activity(note)
    assert len(workflow_activity(note)["activity"]) == 1
    assert updated["decision"] == saved["decision"]
    answer = workflow_decision(
        WorkflowDecision(
            project="fixture", expected_prompt=question["prompt"], answer="Keep the present size"
        )
    )
    assert answer["decision"] is None
    assert answer["decision_answers"][-1]["answer"] == "Keep the present size"


def test_selection_requires_a_current_concept(tmp_path, monkeypatch):
    from mccad.design_workflow import ConceptDiagram, WorkflowFocus, workflow_focus

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "fixture"
    study = review()
    item = study.concepts[0]
    assert "diagram" not in item.model_dump()
    item.diagram = ConceptDiagram(
        constraint="Static load",
        action="Shorten the arm",
        test="Measure tip deflection",
        principle="lever",
    )
    saved = workflow_save_review(
        WorkflowReviewWrite(project=project, expected_version=0, review=study)
    )
    assert saved["review"]["concepts"][0]["diagram"]["principle"] == "lever"
    args = {
        "project": project,
        "panel": "design",
        "review_version": saved["review_version"],
        "concept": item.id,
    }
    assert workflow_focus(WorkflowFocus(**args))["command"]
    assert workflow_focus(WorkflowFocus(project=project, panel="environment"))["command"]
    for changes in [
        {"concept": "new"},
        {"panel": "options"},
        {"review_version": 10},
        {"branch": "different"},
        {"review_version": None},
    ]:
        with pytest.raises(ValueError):
            workflow_focus(WorkflowFocus(**(args | changes)))
    assert workflow_read(WorkflowProject(project=project)) == saved
    workflow_save_notes(
        WorkflowNotes(project=project, notes="Moved", expected_version=saved["version"])
    )
    with pytest.raises(ValueError):
        workflow_focus(WorkflowFocus(**args))


def test_early_visual_decision_uses_pinned_brief_and_explicit_answer(tmp_path, monkeypatch):
    import asyncio
    import json

    from mccad.chat_tools import profile
    from mccad.design_workflow import WorkflowDecision, workflow_decision

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "press"
    turn = tmp_path / "turn"
    turn.mkdir()
    (turn / "context.json").write_text(json.dumps({"project": project}))
    question = {
        "prompt": "How should it move?",
        "suggestion": "Pivot — short travel",
        "alternatives": ["Slide — straight travel"],
        "principles": ["lever", "slide"],
        "diagrams": [
            [{"shape": "line", "xyxy": [15, 30, 90, 60], "tone": "part", "label": "Arm"}],
            [{"shape": "arrow", "xyxy": [30, 40, 78, 40], "tone": "action", "label": "Slide"}],
        ],
    }
    target = WorkflowProject(project=project)
    with pytest.raises(ValueError, match="draft"):
        workflow_decision(WorkflowDecision(project=project, question=question))

    async def exercise():
        server = profile(turn)

        async def ask():
            return await server.call_tool("clarify_design", {"questions": [question]})

        with pytest.raises(Exception, match="Read the current"):
            await ask()
        await server.call_tool("read_project_workflow", {})
        workflow_save_notes(WorkflowNotes(project=project, notes="New brief", expected_version=0))
        with pytest.raises(Exception, match="current brief"):
            await ask()
        await server.call_tool("read_project_workflow", {})
        await ask()
        assert workflow_read(target)["decision"] == question
        assert not workflow_read(target)["evidence"]
        with pytest.raises(Exception, match="changed"):
            await ask()

    asyncio.run(exercise())
    result = workflow_decision(
        WorkflowDecision(project=project, expected_prompt=question["prompt"], answer="Slide")
    )
    assert result["decision"] is None and result["decision_answers"][-1]["answer"] == "Slide"


def test_choice_sketches_are_bounded_and_ordered():
    from pydantic import ValidationError

    from mccad.design_workflow import DesignDecision

    basic = {"prompt": "Where?", "suggestion": "Upper", "alternatives": ["Lower"]}
    for bad in (
        [[{"shape": "line", "xyxy": [1, 2, 3, 4]}]],
        [[{"shape": "line", "xyxy": [1, 2, 3, 101]}]] * 2,
        [[{"shape": "html", "xyxy": [0, 0, 80, 80]}]] * 2,
        [[{"shape": "box", "xyxy": [0, 0, 90, 90]}] * 15] * 2,
    ):
        with pytest.raises(ValidationError):
            DesignDecision(**basic, diagrams=bad)


def test_finish_intake_is_a_pinned_comparison_and_not_an_answer(tmp_path, monkeypatch):
    import asyncio
    import json

    from mccad.chat_tools import profile
    from mccad.design_workflow import ConceptDiagram, WorkflowDecision, workflow_decision

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    target = WorkflowProject(project="intake")
    saved = workflow_decision(
        WorkflowDecision(
            project=target.project,
            question={"prompt": "Mount?", "suggestion": "Clamp", "alternatives": ["Stand"]},
        ),
        planning_version=0,
    )
    turn = tmp_path / "turn"
    turn.mkdir()
    (turn / "context.json").write_text(
        json.dumps(
            {
                "project": target.project,
                "goal_task": "concepts",
                "intake_version": saved["version"],
            }
        )
    )
    study = review()
    study.concepts = study.concepts[:2]
    for concept, action in zip(study.concepts, ["Shorten arm", "Redistribute load"], strict=True):
        concept.diagram = ConceptDiagram(
            constraint="Static load", action=action, test="Measure deflection", principle="lever"
        )

    async def exercise():
        server = profile(turn)
        assert {t.name for t in await server.list_tools()} == {
            "set_workflow_review",
            "read_project_workflow",
            "search_project_pdf",
        }
        await server.call_tool("read_project_workflow", {})
        with pytest.raises(Exception, match="two distinct concepts"):
            await server.call_tool("set_workflow_review", {"review": review().model_dump()})
        assert workflow_read(target)["decision"] == saved["decision"]
        await server.call_tool("set_workflow_review", {"review": study.model_dump()})
        await server.call_tool("read_project_workflow", {})
        with pytest.raises(Exception, match="already saved"):
            await server.call_tool("set_workflow_review", {"review": study.model_dump()})
        from mccad.design_workflow import WorkflowActivity, workflow_activity

        workflow_activity(WorkflowActivity(project=target.project, id="other", text="Other edit"))
        with pytest.raises(Exception, match="brief changed"):
            await server.call_tool("read_project_workflow", {})

    asyncio.run(exercise())
    state = workflow_read(target)
    assert not state["decision_answers"] and not state.get("decision")
    assert state["steps"][-2]["kind"] == "deferred"
    assert state["notes"] == saved["notes"] and state["brief_version"] == saved["brief_version"]
    assert len(state["review"]["concepts"]) == 2


def test_first_draft_is_preview_only_and_has_no_question_tools(tmp_path, monkeypatch):
    import asyncio
    import json

    from mccad.chat_agent import instructions
    from mccad.chat_tools import Context, profile
    from mccad.desktop_chat import Prompt

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    data = {"project": "new-part", "goal_task": "draft", "intake_version": 0}
    for override in ({"sketch": "bad"}, {"base": "0" * 64}, {"intake_version": None}):
        with pytest.raises(ValueError):
            Context.model_validate(data | override)
    request = Prompt(
        action="prompt", turn="a" * 32, text="Start now", provider="codex", context=data
    )
    assert "Do not ask further questions" in instructions(request)
    assert "new-part" in instructions(request)
    (tmp_path / "context.json").write_text(json.dumps(data))
    tools = {t.name for t in asyncio.run(profile(tmp_path).list_tools())}
    assert {"set_brief_checks", "iteration_preview", "change_preview"} <= tools
    assert not tools.intersection(
        {
            "clarify_design",
            "resolve_design_question",
            "apply",
            "restore_revision",
            "update_design_brief",
            "set_workflow_review",
            "remove_project_reference",
        }
    )


def test_decision_concept_links_are_optional_distinct_and_in_answer_order():
    from mccad.design_workflow import DesignDecision

    question = {"prompt": "Which motion?", "suggestion": "Slide", "alternatives": ["Fold"]}
    assert "concept_ids" not in DesignDecision(**question).model_dump()
    links = ["sliding", "folding"]
    linked = DesignDecision(**question, concept_ids=links)
    assert linked.model_dump()["concept_ids"] == links
    for ids in [["one"], ["one", "one"], ["one", "two", "three"]]:
        with pytest.raises(ValueError):
            DesignDecision(**question, concept_ids=ids)
    with pytest.raises(ValueError):
        DesignDecision(prompt="Which?", suggestion="Slide", concept_ids=links)

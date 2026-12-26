import asyncio
import json
import os
import subprocess
import sys
from uuid import uuid4

import cadquery as cq
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from examples.configuration_fixture import matching_plates, settings
from mccad.revisions import Missing, Read, Write, commit, read

CHAT_TOOL_NAMES = frozenset(
    {
        "project_sources",
        "propose_design_goals",
        "inspect_design_goals",
        "design_optimize",
        "goal_layout",
        "decision_explain",
        "decision_reconsider",
        "harness_tree_solve",
        "image_trace",
        "image_to_cad",
        "robot_compare",
        "robot_inputs",
        "robot_hybrid_preview",
        "harness_assembly",
        "wire_assembly",
        "four_bar_travel",
        "profile_compose",
        "review_history",
        "revision_recheck",
        "eda_route",
        "joint_compare",
        "four_bar_solve",
        "assembly_check_fit",
        "assembly_verify",
        "assembly_edit",
        "assembly_review",
        "assembly_review_status",
        "assembly_revision",
        "cad_export",
        "cad_import",
        "cad_validate_exchange",
        "cam_setup_plan",
        "cam_sequence",
        "cam_simulate",
        "circuit_power_budget",
        "eda_design_read",
        "eda_export",
        "eda_import",
        "eda_plan",
        "eda_validate",
        "job_cancel",
        "job_events",
        "job_retry",
        "job_status",
        "study_define",
        "study_materialize",
        "study_results",
        "study_submit",
        "analysis_case_plan",
        "analysis_result",
        "analysis_run",
        "assembly_solve",
        "assembly_tree",
        "bom_generate",
        "catalog_lock",
        "catalog_part_get",
        "catalog_search",
        "clarify_design",
        "post_design_update",
        "write_project_chat",
        "read_project_discussions",
        "simulator_catalog",
        "run_simulator",
        "suggest_subsystems",
        "resolve_design_question",
        "swerve_draft",
        "estimate_viewed_parts",
        "engineering_review",
        "change_preview",
        "design_schema",
        "drawing_generate",
        "drawing_plan",
        "electromechanical_plan",
        "fabrication_packet",
        "feature_plan",
        "geometry_measure",
        "geometry_query",
        "harness_plan",
        "joint_check",
        "iteration_preview",
        "mass_properties",
        "material_assign",
        "material_lookup",
        "mcad_ecad_check",
        "model_tree",
        "motion_case_plan",
        "motion_run",
        "plate_preview",
        "project_configure",
        "release_preflight",
        "revision_read",
        "simulation_export",
        "set_brief_checks",
        "set_workflow_review",
        "read_project_workflow",
        "restore_project_brief",
        "restore_revision",
        "remove_project_reference",
        "link_concept_preview",
        "sketch_solve",
        "drawing_inspect",
        "drawing_preview",
        "sketch_preview",
        "search_project_pdf",
        "thermal_case_plan",
        "thermal_result",
        "thermal_run",
        "tolerance_evaluate",
        "update_design_brief",
    }
)


def run_chat(request):
    process = subprocess.run(
        [sys.executable, "-m", "mccad.desktop_chat"],
        input=json.dumps(request) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=90,
    )
    return [json.loads(line) for line in process.stdout.splitlines()]


def test_chat_options_apply_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    turn = uuid4().hex
    events = run_chat(
        {
            "action": "prompt",
            "turn": turn,
            "text": "Design an 80 x 45 x 8 mm plate with a 6 mm hole",
            "context": {"project": "chat-locator"},
        }
    )
    assert events[-1] == {"event": "done"}
    trace = tmp_path / "desktop" / "traces" / (events[0]["id"] + ".jsonl")
    assert trace.stat().st_mode & 0o777 == 0o600
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    assert all(row["turn"] == turn for row in rows)
    assert any(row["event"] == "tool_finish" and row["tool"] == "plate_preview" for row in rows)
    assert "Design an" not in trace.read_text()
    updates = [event["activity"] for event in events if event["event"] == "activity"]
    assert updates[-1]["state"] == "done"
    assert any(step["state"] == "running" for update in updates for step in update["steps"])
    assert "Design an" not in json.dumps(updates)
    options = [event["option"] for event in events if event["event"] == "option"]
    assert [option["label"] for option in options] == ["8 mm plate", "10 mm plate"]
    assert all(option["ready"] for option in options)
    assert {option["design_title"] for option in options} == {"Aluminum plate · 80 × 45 mm"}
    assert all("handle" not in option for option in options)
    with pytest.raises(Missing):
        read(Read(project="chat-locator"))

    # A new process can apply the original receipt after closing the pane.
    request = {"action": "apply", "turn": turn, "option": options[1]["id"]}
    picked = run_chat(request)
    accepted = next(event for event in picked if event["event"] == "accepted")
    assert accepted["revision"] == options[1]["revision"]
    run = next(event["run"] for event in picked if event["event"] == "published")
    bundle = tmp_path / "v2" / run
    part = cq.importers.importStep(str(bundle / "assembly.step")).solids().val()
    assert part.BoundingBox().zlen == pytest.approx(10)
    assert json.loads((tmp_path / "desktop" / "present.json").read_text())["run"] == run
    saved = read(Read(project="chat-locator"))
    assert saved["revision"] == accepted["revision"]
    assert saved["metadata"]["title"] == "Aluminum plate · 80 × 45 mm"
    retry = run_chat(request)
    assert next(event for event in retry if event["event"] == "accepted") == accepted
    stale = run_chat(request | {"option": options[0]["id"]})
    assert any("STALE_BASE" in event["text"] for event in stale if event["event"] == "error")


def test_chat_tools_pin_project_base_and_hide_commit(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    design = commit(
        Write(
            project="optical-plate",
            key="configuration-base",
            source=matching_plates(),
            metadata=settings(),
        )
    )
    turn = uuid4().hex
    directory = tmp_path / "desktop" / "chats" / turn
    directory.mkdir(parents=True)
    (directory / "context.json").write_text(
        json.dumps({"project": "optical-plate", "base": design["revision"]})
    )

    async def exercise():
        command = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.chat_tools", turn],
            env=dict(os.environ),
        )
        async with stdio_client(command) as channel, ClientSession(*channel) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert tools == CHAT_TOOL_NAMES
            ideas = [
                {"name": "Feed", "purpose": "Meter the input"},
                {"name": "Sort", "purpose": "Separate outputs"},
            ]
            for topic in ("testing", "purchasing", "assembly"):
                args = {"topic": topic, "text": "Check this version before building."}
                if topic == "testing":
                    args["thread_title"] = "Drop tests"
                result = await session.call_tool("post_design_update", args)
                assert "closing message" in result.structuredContent.pop("next")
                assert result.structuredContent == {
                    **args,
                    "topic": "checks" if topic == "testing" else topic,
                    "turn": turn,
                    "project": "optical-plate",
                    "branch": "main",
                }
                assert (await session.call_tool("post_design_update", args)).isError
            offered = await session.call_tool("suggest_subsystems", {"suggestions": ideas})
            assert offered.structuredContent == {"suggestions": ideas}
            for bad in [ideas[:1], ideas * 3, [ideas[0], dict(ideas[0], name=" FEED ")]]:
                assert (await session.call_tool("suggest_subsystems", {"suggestions": bad})).isError
            foreign = await session.call_tool(
                "geometry_query",
                {
                    "request": {
                        "source": {"kind": "native", "project": "other", "revision": "a" * 64},
                    }
                },
            )
            assert foreign.isError and "attached to this turn" in foreign.content[0].text
            foreign_settings = await session.call_tool(
                "project_configure",
                {
                    "label": "Foreign configuration",
                    "request": {
                        "project": "other",
                        "key": "change",
                        "base": "a" * 64,
                        "settings": {"active_configuration": "stock"},
                    },
                },
            )
            assert (
                foreign_settings.isError
                and "project and base attached" in foreign_settings.content[0].text
            )
            opened = await session.call_tool("revision_read", {})
            assert opened.structuredContent["context"]["project"] == "optical-plate"
            for field in ({"project": "different-plate"}, {"base": "b" * 64}, {"branch": "other"}):
                result = await session.call_tool(
                    "change_preview",
                    {
                        "label": "Out of scope",
                        "request": {
                            "project": "optical-plate",
                            "key": "fixture",
                            "source": {"kind": "custom.v1", "graph": {}},
                        }
                        | field,
                    },
                )
                assert result.isError and "project and base attached" in result.content[0].text
            checked = await session.call_tool(
                "project_configure",
                {
                    "label": "Use standard stock",
                    "request": {
                        "project": "optical-plate",
                        "key": "stock",
                        "base": design["revision"],
                        "settings": {"active_configuration": "stock"},
                    },
                },
            )
            assert not checked.isError and checked.structuredContent["ready"]
            return checked.structuredContent

    selected = asyncio.run(exercise())
    assert read(Read(project="optical-plate"))["revision"] == design["revision"]
    events = run_chat({"action": "apply", "turn": turn, "option": selected["id"]})
    assert any(
        event["event"] == "accepted" and event["revision"] == selected["revision"]
        for event in events
    )
    accepted = read(Read(project="optical-plate"))
    assert accepted["metadata"]["active_configuration"] == "stock"
    assert accepted["source"]["graph"]["features"]["rear_outline"]["size"][0] == pytest.approx(50.8)


def test_chat_updates_shared_brief_and_restores_cad_with_history(tmp_path, monkeypatch):
    from mccad.design_workflow import WorkflowProject, workflow_read
    from mccad.project_timeline import ProjectTimeline, project_timeline

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "timeline-review"
    first = commit(Write(project=project, key="history-first", source=matching_plates()))
    second = commit(
        Write(
            project=project,
            key="history-second",
            base=first["revision"],
            metadata=settings(),
        )
    )
    turn = uuid4().hex
    directory = tmp_path / "desktop" / "chats" / turn
    directory.mkdir(parents=True)
    (directory / "context.json").write_text(
        json.dumps({"project": project, "base": second["revision"]})
    )
    (directory / "brief-scope.json").write_text('{"switch_hook":false,"require_pla":false}')

    async def exercise():
        command = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.chat_tools", turn],
            env=dict(os.environ),
        )
        async with stdio_client(command) as channel, ClientSession(*channel) as session:
            await session.initialize()
            initial_brief = await session.call_tool("read_project_workflow", {})
            assert not initial_brief.isError
            initial = await session.call_tool(
                "update_design_brief", {"markdown": "Retain the 6 mm bore."}
            )
            assert not initial.isError
            saved = await session.call_tool(
                "update_design_brief", {"markdown": "Use the revised mounting pattern."}
            )
            assert not saved.isError
            steps = project_timeline(ProjectTimeline(project=project, limit=100))["steps"]
            older = next(step for step in steps if step["detail"] == "Retain the 6 mm bore.")
            restored_notes = await session.call_tool("restore_project_brief", {"step": older["id"]})
            assert (
                not restored_notes.isError
                and restored_notes.structuredContent["brief"] == "Retain the 6 mm bore."
            )
            option = await session.call_tool("restore_revision", {"revision": first["revision"]})
            assert not option.isError, option.content
            assert option.structuredContent["kind"] == "restore"
            assert option.structuredContent["ready"]
            return option.structuredContent["id"]

    run = asyncio.run(exercise())
    assert read(Read(project=project))["revision"] == second["revision"]
    before = project_timeline(ProjectTimeline(project=project, limit=100))
    assert before["head"] == second["revision"]
    assert any(
        row["run"] == run and row["kind"] == "option" for row in before["steps"] if row.get("run")
    )
    done = run_chat({"action": "apply", "turn": turn, "option": run})
    accepted = next(event["revision"] for event in done if event["event"] == "accepted")
    actual = read(Read(project=project))
    assert actual["revision"] == accepted
    assert actual["parent"] == second["revision"]
    assert actual["restored_from"] == first["revision"]
    timeline = project_timeline(ProjectTimeline(project=project, limit=100))
    assert {first["revision"], second["revision"], accepted} == {
        row["revision"] for row in timeline["steps"] if row["kind"] == "revision"
    }
    assert workflow_read(WorkflowProject(project=project))["notes"] == "Retain the 6 mm bore."


def test_chat_recovers_missing_base_only_for_current_project(tmp_path, monkeypatch):
    from mccad.desktop_chat import Prompt, attach_current
    from mccad.packages import materialize
    from mccad.revisions import Materialize

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    project = "chat-follow"
    request = Prompt(
        action="prompt",
        turn=uuid4().hex,
        text="Lower the deck",
        context={"project": project},
        provider="codex",
    )
    assert attach_current(request).context.base is None
    head = commit(Write(project=project, key="first", source=matching_plates()))
    assert attach_current(request).context.base == head["revision"]
    run = materialize(Materialize(project=project, revision=head["revision"]))["run"]
    viewed = request.model_copy(
        update={"context": request.context.model_copy(update={"viewed_run": run})}
    )
    pinned = attach_current(viewed)
    assert pinned.context.base == head["revision"]

    commit(Write(project="another", key="foreign", source=matching_plates()))
    with pytest.raises(ValueError, match="current CAD"):
        attach_current(
            viewed.model_copy(
                update={"context": viewed.context.model_copy(update={"project": "another"})}
            )
        )
    commit(Write(project=project, base=head["revision"], key="later", source=matching_plates()))
    with pytest.raises(ValueError, match="current CAD"):
        attach_current(viewed)
    assert attach_current(pinned) == pinned
    assert read(Read(project=project))["revision"] != head["revision"]


def test_chat_progress_reports_worker_and_failed_preview(tmp_path, monkeypatch):
    from mccad import desktop_chat
    from mccad.chat_tools import write_progress

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    events = []
    monkeypatch.setattr(
        desktop_chat, "emit", lambda event, **fields: events.append((event, fields))
    )

    async def rejecting_turn(request, path, executable, respond, **kwargs):
        respond("tool_start", tool="swerve_draft")
        write_progress(path, "swerve_vendor", "readback")
        await asyncio.sleep(0.6)
        respond("tool_start", tool="clarify_design")
        respond("status", text="Queued question")
        respond("tool_finish", tool="swerve_draft", outcome="failed")
        respond("provider_error", tool="swerve_draft", text="STALE_BASE")
        respond("tool_finish", tool="clarify_design", outcome="completed")
        respond("delta", text="CAD ready")

    monkeypatch.setattr(desktop_chat, "codex_turn", rejecting_turn)
    request = desktop_chat.Prompt(
        action="prompt",
        provider="codex",
        turn=uuid4().hex,
        text="Lower the deck",
        context={"project": "chat-progress"},
    )
    asyncio.run(desktop_chat.run(request, None))
    assert [payload["text"] for event, payload in events if event == "status"] == [
        "Reopening the full drivetrain STEP"
    ]
    assert events[-1][0] == "delta"
    assert "No CAD preview" in events[-1][1]["text"] and "History" in events[-1][1]["text"]
    assert "CAD ready" not in events[-1][1]["text"]


def test_subsystem_invitation_is_scoped_and_nonblocking(tmp_path):
    from mccad.chat_agent import report_tool
    from mccad.chat_tools import profile

    async def exercise():
        for context in ({"offer_subsystems": False}, {"discussion_topic": "checks"}):
            (tmp_path / "context.json").write_text(json.dumps({"project": "cell", **context}))
            names = {tool.name for tool in await profile(tmp_path).list_tools()}
            assert "suggest_subsystems" not in names

    asyncio.run(exercise())
    events = []
    result = {
        "suggestions": [
            {"name": "Feed", "purpose": "Meter the input"},
            {"name": "Sort", "purpose": "Separate outputs"},
        ]
    }
    report_tool("suggest_subsystems", result, lambda event, **data: events.append((event, data)))
    assert events == [("subsystem_suggestions", result)]


def test_thread_receipt_scope_and_topics(tmp_path, monkeypatch):
    from mcp.server.fastmcp.exceptions import ToolError

    from mccad.chat_agent import report_tool
    from mccad.chat_tools import profile
    from mccad.project_chat import ProjectChatRead, read_project_chat

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    key = {"project": "plate", "branch": "preview"}
    (tmp_path / "context.json").write_text(json.dumps(dict(key, discussion_topic="checks")))

    async def exercise():
        tools = profile(tmp_path)
        for args in [
            {"topic": "testing", "text": "Already here"},
            {"topic": "assembly", "text": "   "},
            {"topic": "unknown", "text": "Wrong topic"},
        ]:
            with pytest.raises(ToolError):
                await tools.call_tool("post_design_update", args)

    asyncio.run(exercise())
    payload = dict(key, turn="d" * 32, topic="assembly", text="Seat the pin.", thread_title="Install hinges")
    events = []
    report_tool("post_design_update", payload, lambda event, **data: events.append((event, data)))
    assert events == [("thread_post", payload)]
    folder = tmp_path / "desktop" / "conversations" / "plate"
    folder.mkdir(parents=True)
    rows = [
        {"text": "Original"},
        {"topic": "checks", "text": "Fit"},
        {"topic": "purchasing", "text": "One pin"},
        {"topic": "assembly", "text": "Seat the pin."},
    ]
    (folder / "preview.json").write_text(json.dumps(dict(key, messages=rows)))
    for topic, row in zip(("design", "testing", "purchasing", "assembly"), rows, strict=True):
        assert read_project_chat(ProjectChatRead(**key, topic=topic))["messages"] == [row]
    assert not read_project_chat(ProjectChatRead(project="plate", topic="assembly"))["found"]


def test_all_topics_accept_native_canvas():
    from typing import get_args

    from mccad.chat_tools import Context
    from mccad.project_chat import DiscussionTopic

    for topic in get_args(DiscussionTopic):
        context = Context.model_validate(
            {
                "project": "bracket",
                "discussion_topic": topic,
                "canvas": {"editor": "design", "panel": topic, "visible": {}},
            }
        )
        assert context.canvas.panel == context.discussion_topic


def test_explicit_checklist_recovery(tmp_path):
    from mccad.desktop_chat import Prompt, route_checklist

    turn = "e" * 32
    path = tmp_path / turn
    path.mkdir()
    text = "Give me a test plan for fit without the clamp. Do I need any hardware?"
    answer = (
        "No hardware required. Test the fit.\n"
        "1. Check the position of the sample.\n"
        "2. Measure clearance at both ends.\n"
        "3. Stop if the component rocks or slips."
    )

    def route(ask=text, reply=answer, topic="design", posted=False):
        context = {"project": "fixture", "discussion_topic": topic, "viewed_run": "a" * 32}
        (path / "context.json").write_text(json.dumps(context))
        prompt = Prompt(action="prompt", turn=turn, text=ask, context=context)
        events = []
        asyncio.run(
            route_checklist(
                prompt, path, reply, posted, lambda kind, **kw: events.append((kind, kw))
            )
        )
        return events

    assert route() == [
        (
            "thread_post",
            {
                "project": "fixture",
                "branch": "main",
                "topic": "checks",
                "turn": turn,
                "text": answer,
            },
        )
    ]
    shopping = (
        "Shopping list for a single fixture. Confirm the actual gauge first.\n"
        "- 4 flat head screws, M5 x 20 mm\n- 4 locking nuts, M5\n- 4 washers, M5"
    )
    steps = (
        "Assembly order for one fixture.\n1. Align the base with the mounting plate.\n"
        "2. Insert the fasteners from above.\n3. Tighten in diagonal pairs."
    )
    assert route("Give me a shopping list", shopping)[0][1]["topic"] == "purchasing"
    assert route("Give me assembly steps", steps)[0][1]["topic"] == "assembly"
    assert not route("Give me a shopping list", "Nothing to buy. " + shopping)
    assert not route("Give me assembly steps", "No assembly required. " + steps)
    assert not route("No test plan yet")
    assert not route("Give me a test plan inline")
    assert not route("Do I need hardware?")
    assert not route("Give me a test plan and assembly steps")
    assert not route(reply="No test needed.")
    assert not route(topic="checks")
    assert not route(posted=True)


@pytest.mark.parametrize("saved", [True, False])
def test_assembly_guide_has_one_step_sequence(tmp_path, monkeypatch, saved):
    from mccad import desktop_chat, make_guide

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    events = []
    monkeypatch.setattr(
        desktop_chat, "emit", lambda kind, **payload: events.append((kind, payload))
    )
    monkeypatch.setattr(desktop_chat, "attach_current", lambda request: request)
    monkeypatch.setattr(make_guide, "publish", lambda context, path: "Guide ready")

    async def reply(request, path, executable, respond, **kwargs):
        respond("thread_post", topic="assembly", text="A different step list")
        if saved:
            (path / "make-draft.json").write_text("{}")
        respond("delta", text="How to assemble this")

    monkeypatch.setattr(desktop_chat, "codex_turn", reply)
    request = desktop_chat.Prompt(
        action="prompt",
        provider="codex",
        turn=uuid4().hex,
        text="How do I assemble it?",
        context={"project": "chat-assembly", "viewed_run": "a" * 32},
    )
    asyncio.run(desktop_chat.run(request, None))
    assert [name for name, _ in events if name in {"make_guide_ready", "thread_post"}] == [
        "make_guide_ready" if saved else "thread_post"
    ]

"""Regression coverage for result routing across native chat profiles."""

import asyncio
import json
from typing import get_args

import pytest

from mccad.chat_agent import DISCOVERY_LABELS, LABELS, PLACEMENT_LABELS
from mccad.chat_routing import (
    TOOL_GROUPS,
    TOOL_TOPICS,
    TOPIC_IDS,
    Destination,
    destination,
    routing_hint,
)
from mccad.chat_tools import profile
from mccad.codex_session import AGENT_TOOLS
from mccad.project_chat import DiscussionTopic

DETAILS = (
    "Here are the checks for this version.\n"
    "1. Check the baseline on a level surface before loading.\n"
    "2. Compare the position of the two reference marks under load.\n"
    "3. Stop if the marks move beyond tolerance. Results are still pending."
)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("how should i test this? heat or sun?", "testing"),
        ("How can we verify the seal?", "testing"),
        ("What tests would tell us whether it leaks?", "testing"),
        ("Where should I buy the bearings?", "purchasing"),
        ("What do I need to buy?", "purchasing"),
        ("Order parts for a prototype", "purchasing"),
        ("Overlay the CAD of the environment", "environment"),
        ("What hardware do we need?", "purchasing"),
        ("How do I put this together?", "assembly"),
        ("How do these pieces go together?", "assembly"),
        ("How should we assemble this?", "assembly"),
        ("Which wiring should I use?", "electrical"),
        ("How did the simulation turn out?", "simulation"),
        ("What are the constraints?", "environment"),
        ("Compare options", "options"),
        ("Give me a cost breakdown", "parts"),
        ("How can I machine the shaft?", "make"),
        ("What changed between versions?", "history"),
    ],
)
def test_natural_questions(question, expected):
    assert destination(question, DETAILS) == expected
    assert expected in routing_hint(question)
    assert destination(question, "Three millimeters.") is None
    assert destination(question + " Please keep this inline.", DETAILS) is None


def test_ambiguity_small_tasks_and_explicit_boundaries():
    assert destination("What do I need to buy?", "Nothing to buy. " + DETAILS) is None
    assert destination("How do I assemble this?", "One-piece design. " + DETAILS) is None
    assert destination("How do I assemble it and what do I buy?", DETAILS) is None
    assert (
        destination("How should I test this?", "> quoted source\n```\n" + DETAILS + "\n```") is None
    )
    assert destination("Explain it", DETAILS, ["revision_read", "read_project_workflow"]) is None
    assert destination("Explain it", DETAILS, ["thermal_run", "harness_plan"]) is None
    assert destination("Explain it", DETAILS, ["thermal_run", "thermal_result"]) == "simulation"
    assert (
        destination("Explain it", DETAILS, ["read_project_workflow", "circuit_power_budget"])
        == "electrical"
    )
    assert (
        destination("How do I test it?", DETAILS, ["manufacturing_parts", "material_lookup"])
        == "testing"
    )
    assert destination("Explain it", DETAILS * 100, ["assembly_solve"]) is None


def test_policy_matches_actual_registered_profiles(tmp_path):
    async def audit():
        names = set()
        for name, context in [
            ("regular", {}),
            ("agent", {"viewed_run": "a" * 32}),
            ("make", {"viewed_run": "b" * 32, "goal_task": "make"}),
            ("discover", {"goal_task": "discover"}),
            ("draft", {"goal_task": "draft", "intake_version": 1}),
            ("placement", {"placement": {"thread": "test", "sha": "1" * 64, "revision": 0}}),
        ]:
            folder = tmp_path / name
            folder.mkdir()
            (folder / "context.json").write_text(json.dumps({"project": "audit", **context}))
            if name in ("agent", "make"):
                (folder / "agent-mode.json").write_text(
                    json.dumps({"version": 1, "parallel_design": name == "agent"})
                )
            names.update(t.name for t in await profile(folder).list_tools())
        return names

    names = asyncio.run(audit())
    assert (
        names == set(TOOL_TOPICS) == set(LABELS | AGENT_TOOLS | DISCOVERY_LABELS | PLACEMENT_LABELS)
    )
    assert sum(len(group.split()) for group in TOOL_GROUPS.values()) == len(names)
    assert set(TOOL_GROUPS) == set(get_args(Destination)) | {"inline"}
    for name in names:
        assert destination("Explain this", "A short answer.", [name]) is None
        expected = TOOL_TOPICS[name]
        if (
            name in {"read_project_workflow", "revision_read", "manufacturing_parts"}
            or expected == "inline"
        ):
            expected = None
        assert destination("Explain this", DETAILS, [name]) == expected


def test_each_sidebar_topic_has_one_scoped_mcp_receipt(tmp_path):
    async def run():
        (tmp_path / "context.json").write_text(
            json.dumps({"project": "fixture", "discussion_topic": "design"})
        )
        server = profile(tmp_path)
        mapped = set()
        for name in get_args(Destination):
            _, post = await server.call_tool("post_design_update", {"topic": name, "text": DETAILS})
            assert post["topic"] == TOPIC_IDS.get(name, name)
            assert post["turn"] == tmp_path.name and post["project"] == "fixture"
            assert post["text"] == DETAILS
            mapped.add(post["topic"])
        assert mapped == set(get_args(DiscussionTopic)) - {"design"}
        (tmp_path / "inline-only.json").write_text("{}")
        assert "post_design_update" not in [t.name for t in await profile(tmp_path).list_tools()]

    asyncio.run(run())


def test_all_registered_chat_tools_have_a_result_policy():
    from mccad.chat_results import CONTEXT, NATIVE, TITLES, receipts

    assert CONTEXT.isdisjoint(NATIVE | TITLES.keys()) and NATIVE.isdisjoint(TITLES)
    assert CONTEXT | NATIVE | TITLES.keys() == set(TOOL_TOPICS)
    for name in NATIVE | CONTEXT:
        assert not list(receipts(name, {"status": "ok"}))
    for name in TITLES:
        value = {
            "status": "pending review",
            "state": "complete",
            "components": {"Frame": {"status": "compiled"}},
        }
        (work,) = receipts(name, value)
        topic = TOOL_TOPICS[name]
        assert work["topic"] == TOPIC_IDS.get(topic, topic)
        assert work["title"] and work["fields"]
        assert work["component"] == (name == "design_team_results")


def test_saved_work_uses_same_guided_and_agent_path():
    from mccad.chat_agent import report_tool
    from mccad.codex_session import item_event

    value = {
        "distance_mm": 9.5,
        "location": "file:///Users/test/private.step",
        "handle": "do not share",
        "api_key": "private",
        "prompt": "prompt",
        "nested": {"local_path": "/tmp/a", "html": "<script/>"},
        "ok": True,
        "list": list(range(400)),
    }
    events = []

    def emit(event, **data):
        if event == "work_result":
            events.append(data["result"])

    report_tool("geometry_measure", value, emit)
    item_event(
        "item/completed",
        {
            "id": "a",
            "type": "mcpToolCall",
            "server": "mccad",
            "tool": "geometry_measure",
            "result": {"structuredContent": value},
        },
        emit,
    )
    assert len(events) == 2 and events[0] == events[1]
    result = events[0]
    assert result["limited"] and len(result["fields"]) == 100
    assert result["fields"][0] == {"label": "Distance mm", "value": "9.5"}
    for secret in ("private", "share", "prompt", "/tmp", "script"):
        assert secret not in json.dumps(result)
    item_event(
        "item/completed",
        {
            "id": "b",
            "type": "mcpToolCall",
            "server": "mccad",
            "tool": "geometry_measure",
            "result": {"isError": True, "structuredContent": value},
        },
        emit,
    )
    assert len(events) == 2


def test_cost_and_team_results_do_not_publish_polling_or_internal_graphs():
    from mccad.chat_results import receipts

    assert not list(receipts("catalog_search", {"offers": [], "matches": 0}))
    assert not list(receipts("job_status", {"state": "pending"}))
    assert not list(receipts("design_team_results", {"pending": ["rail"]}))
    workers = list(
        receipts(
            "design_team_results",
            {
                "components": {
                    "rail": {"graph": {"solid": 1}, "status": "compiled"},
                    "base": {"status": "needs_repair", "error": "Check the bore."},
                }
            },
        )
    )
    assert [r["title"] for r in workers] == ["rail", "base"]
    assert "solid" not in json.dumps(workers)
    assert workers[1]["fields"][1]["value"] == "Check the bore."
    (estimate,) = receipts(
        "estimate_viewed_parts",
        {
            "subtotal_minor": {"USD": 200},
            "unpriced_purchase_lines": 1,
            "items": [
                {
                    "item": "Body",
                    "quantity": 1,
                    "method": "buy",
                    "total_minor": 200,
                    "currency": "USD",
                },
                {"item": "Clip", "quantity": 2, "method": "buy"},
            ],
        },
    )
    assert "USD 2.00" in estimate["summary"]
    assert "Unpriced" in estimate["fields"][-1]["value"]


def test_saved_panel_updates_are_optional_and_scoped(tmp_path, monkeypatch):
    from hashlib import sha256

    import mccad.project_chat as reader

    monkeypatch.setattr(reader, "outputs", lambda: tmp_path)
    folder = tmp_path / "desktop"
    (folder / "panel-activity").mkdir(parents=True)
    (folder / "conversations" / "fixture").mkdir(parents=True)
    for branch in ["main", "draft"]:
        entry = {
            "text": branch,
            "id": "report",
            "panel": "checks",
            "origin": "design",
            "date": 2,
            "run": "a" * 32,
        }
        digest = sha256(f"fixture/{branch}".encode()).hexdigest()
        (folder / "panel-activity" / f"{digest}.json").write_text(json.dumps({"updates": [entry]}))
        (folder / "conversations" / "fixture" / f"{branch}.json").write_text(
            json.dumps({"messages": [{"text": "Earlier", "recorded_at": 1}]})
        )

    def read(**kwargs):
        return reader.read_project_chat(reader.ProjectChatRead(project="fixture", **kwargs))[
            "messages"
        ]

    assert len(read()) == 1
    assert [r["text"] for r in read(include_activity=True, topic="design")] == ["Earlier", "main"]
    assert read(include_activity=True, topic="testing", branch="draft")[0]["text"] == "draft"
    assert not read(include_activity=True, topic="assembly")


def test_desktop_results_inventory_and_owner(tmp_path, monkeypatch):
    import csv

    from mccad.desktop_results import PANELS, PASSIVE, publish
    from mccad.project_chat import ProjectChatRead, read_project_chat

    with open("contracts/mcp-roadmap.csv") as stream:
        names = {
            row["tool"]
            for row in csv.DictReader(stream)
            if row["status"] in {"available", "desktop_only"}
        }
    assert not names - PANELS.keys() - PASSIVE - TOOL_TOPICS.keys()
    assert not PANELS.keys() & PASSIVE
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    for branch in ("main", "alternate"):
        root = tmp_path / "desktop" / "conversations" / "fixture"
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{branch}.json").write_text(
            json.dumps({"project": "fixture", "branch": branch, "messages": []})
        )

    def load(branch):
        return read_project_chat(
            ProjectChatRead(project="fixture", branch=branch, include_activity=True)
        )["messages"]

    result = {"distance_mm": 7.5}
    target = {"project": "fixture", "branch": "alternate"}
    publish("geometry_measure", {}, result)
    publish(
        "geometry_measure", {**target, "source": {"kind": "native", "project": "different"}}, result
    )
    publish("workflow_read", target, result)
    publish("geometry_measure", target, {"error": "missing"})
    assert not load("main") and not load("alternate")
    for _ in range(2):
        publish("geometry_measure", {"source": {"kind": "native", **target}}, result)
    assert not load("main")
    (row,) = load("alternate")
    assert "7.5" in row["text"] and row["topic"] == "design" and row["result_id"].startswith("mcp-")


def test_goal_receipt_distinguishes_probe_travel_from_empty_wall_flags():
    from mccad.chat_results import receipts

    result = {
        "flags": [],
        "access": {
            "status": "blocked",
            "input": {"start_mm": [0.0, 5.0, 12.0], "length_mm": 6.01},
        },
    }
    (blocked,) = receipts("inspect_design_goals", result)
    assert blocked["summary"] == "Probe touched part from (0, 5, 12) mm · 6.01 mm travel"
    result["access"]["status"] = "clear"
    result["access"]["input"]["length_mm"] = 5.99
    result["flags"] = [{"detail": "Thin wall"}]
    (clear,) = receipts("inspect_design_goals", result)
    assert clear["summary"].startswith("Probe path clear")
    assert "5.99 mm travel" in clear["summary"] and "Review flags" in clear["summary"]
    assert any(row["value"] == "Thin wall" for row in clear["fields"])

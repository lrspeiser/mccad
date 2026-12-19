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

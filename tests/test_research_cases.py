"""Keep the live usability benchmark ordinary, isolated and uncoached."""

import asyncio
import json
import re

import pytest

from desktop.tests import research_cases_mcp as bench


def test_prompts_describe_needs_without_prescribing_dimensions():
    assert len(bench.CASES) == 5
    for text in bench.CASES.values():
        assert not re.search(r"""\d\s*(mm|cm|inches|inch|in\b|ft|°|["′″])""", text, re.IGNORECASE)
        assert not re.search(r"https?://|look up|research|MCP|call tool", text, re.IGNORECASE)


def test_first_turn_has_no_hidden_answers_or_followup(monkeypatch, tmp_path):
    user, engine = object(), object()
    text = next(iter(bench.CASES.values()))
    empty = {"running": False, "mode": "agent", "messages": 0}
    final = {
        **empty,
        "project": "fixture",
        "messages": 2,
        "findings": 1,
        "decisions": 1,
        "visibleCAD": False,
    }
    views = iter([empty, final])
    sent = []

    async def fake(client, tool, **kwargs):
        if tool == "user_view":
            assert client is user
            return next(views)
        if tool == "user_message":
            assert client is user
            sent.append(kwargs)
            return {}
        assert client is engine and kwargs["request"]["project"] == "fixture"
        if tool == "project_chat_read":
            return {"messages": [{"role": "user", "text": text}]}
        assert tool == "workflow_read"
        return {"notes": "Recorded an uncertainty"}

    monkeypatch.setattr(bench, "call", fake)
    result = asyncio.run(bench.capture(user, engine, tmp_path, text))
    assert result["brief_saved"] and result["first_choice_s"] is not None
    assert sent == [{"text": text}]
    assert json.loads((tmp_path / "result.json").read_bytes())["end"] == final


def test_nonempty_workspace_stops_before_send(monkeypatch, tmp_path):
    async def used(client, tool, **kwargs):
        assert tool == "user_view"
        return {"messages": 2, "running": False, "mode": "agent"}

    monkeypatch.setattr(bench, "call", used)
    with pytest.raises(RuntimeError, match="fresh idle"):
        asyncio.run(bench.capture(None, None, tmp_path, "Try something"))

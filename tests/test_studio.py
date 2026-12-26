"""Offline QA of the Outpace Design Studio contract. No model or CAD is mocked as a scored run."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.studio import session
from mccad.studio.providers import TOOLS, command_for
from mccad.studio.report import public


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    monkeypatch.delenv("MCCAD_EXECUTABLE", raising=False)
    return tmp_path


def test_studio_schema(workspace):
    with pytest.raises(ValidationError):
        session.Message(thread="../", provider="gpt", text="test")
    with pytest.raises(ValueError):
        session.folder("bad/path")
    with pytest.raises(ValidationError):
        session.Message(thread="qa", provider="open", text="test")
    with pytest.raises(ValidationError):
        session.Stroke(view="side", revision=0, points=[[0, 0]] * 241)


def test_marker_brief(workspace):
    ink = session.Stroke(
        view="top", revision=3, points=[[0.40, 0.30], [0.41, 0.32]], targets=["battery case"]
    )
    s = {
        "active": 3,
        "revisions": [{"id": 3, "parameters": {"battery_x": 31.0}}],
        "turns": [{"status": "running", "text": "Move this", "ink": [ink.model_dump()]}],
    }
    msg = session.brief(s)
    assert "battery case" in msg and '"battery_x": 31.0' in msg and "0.41" in msg
    assert "840" in msg


def test_turn_boundaries(workspace):
    arg = {"started": 1, "id": "a", "status": "running", "calls": []}
    session.change("test", lambda s: s["turns"].append(arg))
    assert session.record("test", "a", "inspect_cad", {}, lambda: {"ok": 1}) == {"ok": 1}
    assert "seconds" in session.state("test")["turns"][0]["calls"][0]
    session.studio_control("test", "cancel")
    with pytest.raises(ValueError, match="cancelled"):
        session.record("test", "a", "inspect_cad", {}, lambda: pytest.fail("stale work"))
    with pytest.raises(ValueError, match="Unknown revision"):
        session.studio_control("test", "restore", 42)


def test_scoped_tools(workspace):
    session.change(
        "qa", lambda s: s["turns"].append({"id": "private", "status": "running", "calls": []})
    )

    async def inventory():
        config = command_for("qa", "private")
        async with (
            stdio_client(StdioServerParameters(**config)) as streams,
            ClientSession(*streams) as client,
        ):
            await client.initialize()
            assert {t.name for t in (await client.list_tools()).tools} == set(TOOLS)

    asyncio.run(inventory())


def test_chat_mcp_rejects_bad_input_before_model(workspace):
    async def check():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            for points, rev in [
                ([[0.5, 0.5], [0.6, 0.6]], 1),
                ([[1.3, 1], [0.5, 0.5]], 0),
                ([[0], [0.5, 0.6]], 0),
            ]:
                request = {
                    "thread": "new",
                    "provider": "gpt",
                    "text": "Move it",
                    "ink": [{"view": "top", "revision": rev, "points": points}],
                }
                result = await client.call_tool("studio_chat", {"request": request})
                assert result.isError
            h = await client.call_tool("studio_history", {"thread": "new"})
            assert not h.structuredContent["turns"]
            r = await client.call_tool(
                "studio_chat",
                {"request": {"thread": "new", "provider": "claude", "text": "/compare ../other"}},
            )
            assert r.isError

    asyncio.run(check())


def test_redaction(workspace):
    path = str(workspace / "drivebase.step")
    data = {
        "turns": [
            {"id": "a", "calls": [{"result": {"file": path}}], "reply": "[file](<" + path + ">)"}
        ],
        "revisions": [{"path": "r1", "receipt": {"file": path}}],
    }
    assert str(workspace) not in json.dumps(public(data))
    assert data["revisions"][0]["receipt"]["file"] == path


def test_shipped_replay():
    f = Path(__file__).parents[1] / "mccad/studio/recorded.html"
    source = f.read_text()
    assert "/Users/" not in source and "/Volumes/" not in source
    runs, _ = json.JSONDecoder().raw_decode(source.split("const studies=", 1)[1])
    assert len(runs) == 2
    assert [a["text"] for a in runs[0]["turns"]] == [a["text"] for a in runs[1]["turns"]]
    for run in runs:
        assert [r["parameters"]["vendor"] for r in run["revisions"] if "receipt" in r] == [
            "x2i",
            "rev",
        ]
        for turn in run["turns"]:
            assert turn["seconds"] > 0 and turn["status"] == "answered" and not turn["ink"]
            calls = [c["tool"] for c in turn["calls"]]
            assert calls[0] == "inspect_cad" and calls[-1] == "export_design"
            assert set(calls) <= set(TOOLS)
            revisions = [v for v in run["revisions"] if v["turn"] == turn["token"]]
            attempts = [c["result"] for c in turn["calls"] if c["tool"] == "revise_design"]
            assert [r["id"] for r in revisions] == [
                a["revision"] for a in attempts if "error" not in a
            ]
            if "ui" in turn:
                u = turn["ui"]
                assert u["feedback_enabled"] and u["attempts"] == len(attempts)
                assert 0 < u["first"] <= u["pass"] < u["ready"]
                assert revisions[-1]["export"]["status"] == "ready"
            assert all(v["iso"] and v["top"] for v in revisions)
            assert all(c["ok"] for c in revisions[-1]["plan"]["checks"])
            assert len(revisions[-1]["receipt"]["sha256"]) == 64

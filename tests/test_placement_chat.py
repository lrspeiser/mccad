"""A STEP question has exactly one pinned file and no unrelated design tools."""

import asyncio
import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.chat_tools import Context, turn_path
from mccad.codex_chat import cli_arguments
from mccad.studio import board


def test_scoped_placement_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "projects"))
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path / "separate"))
    key = "a" * 64
    thread = "board_1234"
    state = {
        "sha": key,
        "source": "sample",
        "title": "Widget",
        "revision": 3,
        "offsets": {"1.1": [4, 0, 0]},
    }
    directory = board.source_cache("sample")
    directory.mkdir(parents=True)
    rows = [
        {"name": "Panel", "id": "1.1", "box": [0, 0, 0, 20, 40, 2]},
        {"name": "Stand", "id": "1.2", "box": [0, 0, -5, 10, 2, 4]},
    ]
    board.save(directory / "index.json", {"sha256": key, "items": rows})
    board.folder(thread).mkdir(parents=True)
    file = board.folder(thread) / "state.json"
    board.save(file, state)
    pin = {"thread": thread, "sha": key, "revision": 3, "target": "1.1"}
    context = Context(project="step-abcd", placement=pin)
    with pytest.raises(ValidationError):
        Context(project="step-abcd", placement=pin, base="f" * 64)
    with pytest.raises(ValidationError):
        Context(project="step-abcd", placement={**pin, "thread": "../../other"})
    turn = "b" * 32
    path = turn_path(turn)
    path.mkdir(parents=True)
    board.save(path / "context.json", context.model_dump())
    args = cli_arguments(path, turn, None, tmp_path, placement=True)
    assert (
        'mcp_servers.mccad.enabled_tools=["placement_inspect", "placement_wiring", "read_project_discussions", "write_project_chat", "simulator_catalog", "run_simulator", "project_sources"]'
        in args
    )

    async def exercise():
        command = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.chat_tools", turn],
            env=dict(os.environ),
        )
        async with stdio_client(command) as channel, ClientSession(*channel) as session:
            await session.initialize()
            assert [t.name for t in (await session.list_tools()).tools] == [
                "read_project_discussions",
                "write_project_chat",
                "simulator_catalog",
                "run_simulator",
                "project_sources",
                "placement_inspect",
                "placement_wiring",
            ]
            result = await session.call_tool("placement_inspect", {"search": "panel"})
            assert not result.isError
            report = result.structuredContent or json.loads(result.content[0].text)
            assert report["selection"]["bounds_mm"] == [4, 0, 0, 24, 40, 2]
            assert report["bounds_mm"] == [0, 0, -5, 24, 40, 4]
            assert report["matches"] == 1
            blocked = await session.call_tool("placement_wiring", {"request": {"action": "build"}})
            assert blocked.isError and "offset" in blocked.content[0].text
            other = await session.call_tool("placement_wiring", {"request": {"source": "c" * 64}})
            assert other.isError
            board.save(file, {**state, "revision": 4})
            result = await session.call_tool("placement_inspect", {})
            assert result.isError and "changed" in result.content[0].text

    asyncio.run(exercise())

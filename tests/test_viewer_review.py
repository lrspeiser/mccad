"""Check pinned viewer commands and signed review diagnostics."""

import json
from pathlib import Path

import pytest

from mccad.packages import publish_files, save
from mccad.review_issues import ReviewIssueList, issue_list
from mccad.revisions import Missing
from mccad.viewer import (
    ViewerCompare,
    ViewerContext,
    ViewerHighlight,
    ViewerOpen,
    ViewStyle,
    viewer_compare,
    viewer_context,
    viewer_highlight,
    viewer_open,
    viewer_set_view,
)


def bundle(workspace, digest_mark, *, clashes):
    root = workspace / "stage"
    root.mkdir()
    (root / "assembly.glb").write_bytes(b"signed viewer fixture")
    save(root, "properties.json", {"interferences": clashes})
    save(
        root,
        "plan.json",
        {
            "fingerprints": {"feature.plate": digest_mark},
            "model": {
                "parts": {"plate": {"body": "plate"}},
                "occurrences": {"front": {"part": "plate"}, "rear": {"part": "plate"}},
            },
            "placements": {"front": {"origin": [0, 0, 0]}, "rear": {"origin": [75, 0, 0]}},
        },
    )
    return publish_files(
        root,
        {
            "project": "fixture",
            "status": "preview",
            "mass_g": 100,
            "solids": 2,
            "interference_count": len(clashes),
        },
    )


def test_signed_comparison_and_independent_queued_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    (tmp_path / "v2").mkdir()
    unsafe = bundle(tmp_path, "a", clashes=[{"a": "front", "b": "rear", "volume_mm3": 2016}])
    safe = bundle(tmp_path, "b", clashes=[])
    choices = [{"kind": "bundle", "handle": item["handle"]} for item in (unsafe, safe)]
    pending = viewer_open(ViewerOpen(target=choices[0]))
    comparison = viewer_compare(ViewerCompare(baseline=choices[0], candidate=choices[1]))
    assert comparison["baseline"]["interference_count"] == 1
    assert comparison["candidate"]["interference_count"] == 0
    assert comparison["difference"]["changes"] == [
        {"occurrence": "front", "changes": ["definition"]},
        {"occurrence": "rear", "changes": ["definition"]},
    ]
    issue = comparison["baseline"]["issues"][0]
    assert issue["code"] == "SOLID_INTERFERENCE"
    assert issue["detail"]["volume_mm3"] == 2016
    assert issue_list(ReviewIssueList(handle=unsafe["handle"]))["issues"] == [issue]
    chosen = viewer_highlight(ViewerHighlight(handle=unsafe["handle"], issue=issue["id"]))
    view = viewer_set_view(ViewStyle(run=safe["run"], preset="top", display="wireframe"))
    directory = tmp_path / "desktop" / "commands"
    assert len(list(directory.glob("*.json"))) == 4
    selection = json.loads((directory / (chosen["command"] + ".json")).read_text())
    assert selection["run"] == unsafe["run"] and selection["occurrences"] == ["front", "rear"]
    assert (
        viewer_context(ViewerContext(command=pending["command"]))["receipt"]["status"] == "queued"
    )
    save(directory, view["command"] + ".receipt", {"status": "applied", "id": view["command"]})
    assert viewer_context(ViewerContext(command=view["command"]))["receipt"]["status"] == "applied"
    with pytest.raises(Missing):
        viewer_open(ViewerOpen(target={"kind": "bundle", "handle": safe["run"] + "." + "0" * 64}))
    with pytest.raises(ValueError, match="Unknown occurrence"):
        viewer_highlight(ViewerHighlight(handle=safe["handle"], occurrences=["missing"]))
    assert not list(Path(tmp_path).glob("desktop/commands/*.tmp"))


def test_desktop_stdio_advertises_the_viewer_and_returns_a_receipt(tmp_path, monkeypatch):
    import asyncio
    import csv
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    (tmp_path / "v2").mkdir()
    result = bundle(tmp_path, "a", clashes=[])

    with Path("contracts/mcp-roadmap.csv").open(newline="") as source:
        expected = {
            row["tool"]
            for row in csv.DictReader(source)
            if row["status"] in {"available", "desktop_only"}
        }

    async def inspect():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.mcp"],
            env={"MCCAD_OUT": str(tmp_path), "MCCAD_DESKTOP": "1"},
        )
        async with stdio_client(params) as channel, ClientSession(*channel) as session:
            await session.initialize()
            assert {tool.name for tool in (await session.list_tools()).tools} == expected
            response = await session.call_tool(
                "viewer_open",
                {
                    "request": {
                        "target": {"kind": "bundle", "handle": result["handle"]},
                    }
                },
            )
            assert not response.isError and response.structuredContent["status"] == "queued"
            receipt = await session.call_tool(
                "viewer_context",
                {
                    "request": {
                        "command": response.structuredContent["command"],
                    }
                },
            )
            assert receipt.structuredContent["receipt"]["status"] == "queued"

    asyncio.run(inspect())

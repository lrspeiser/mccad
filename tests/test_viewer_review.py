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


def test_files_scope_and_confirmation(tmp_path, monkeypatch):
    from mccad.viewer import ViewerFiles, viewer_files

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    with pytest.raises(ValueError, match="Open Outpace"):
        viewer_files(ViewerFiles())
    version = "c" * 64
    entry = "design/desk/main"
    snapshot = {
        "version": version,
        "library": {
            "files": [{"id": entry}],
            "trash": [{"id": "step/other"}],
            "active": entry,
            "ready": True,
        },
    }
    root = tmp_path / "desktop"
    root.mkdir(exist_ok=True)
    (root / "files.json").write_text(json.dumps(snapshot))
    assert viewer_files(ViewerFiles()) == snapshot
    with pytest.raises(ValueError, match="Confirm"):
        ViewerFiles(operation="delete", entry=entry, version=version)
    with pytest.raises(ValueError, match="Confirm"):
        ViewerFiles(operation="start_fresh", version=version)
    with pytest.raises(ValueError, match="entry ID"):
        ViewerFiles(operation="start_fresh", version=version, entry=entry, confirm=True)
    with pytest.raises(ValueError, match="changed"):
        viewer_files(ViewerFiles(operation="restore_all", version="b" * 64))
    with pytest.raises(ValueError, match="matching"):
        viewer_files(ViewerFiles(operation="restore", entry=entry, version=version))
    with pytest.raises(ValueError, match="Confirm"):
        ViewerFiles(operation="empty_trash", version=version)
    with pytest.raises(ValueError, match="design entry"):
        viewer_files(ViewerFiles(operation="open", entry="step/other", version=version))
    with pytest.raises(ValueError, match="changed"):
        viewer_files(ViewerFiles(operation="open", entry=entry, version="a" * 64))
    for op, key in (
        ("open", entry),
        ("empty_trash", None),
        ("delete", entry),
        ("restore", "step/other"),
        ("start_fresh", None),
        ("restore_all", None),
    ):
        result = viewer_files(ViewerFiles(operation=op, entry=key, version=version, confirm=True))
        assert result["status"] == "queued"
        data = json.loads((root / "commands" / (result["command"] + ".json")).read_bytes())
        assert (
            data["action"] == "library" and data["operation"] == op and data["version"] == version
        )
        assert data["entry"] == key
    assert viewer_files(ViewerFiles()) == snapshot  # Only the Mac applies the change.


def test_trash_filters_chat_discovery_by_branch_before_paging(tmp_path, monkeypatch):
    from mccad.project_chat import ProjectChatList, list_project_chats

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    folder = tmp_path / "desktop" / "conversations" / "desk"
    folder.mkdir(parents=True)
    for branch in ["main", "test"]:
        (folder / f"{branch}.json").write_text(json.dumps({"project": "desk", "branch": branch}))
    trash = tmp_path / "desktop" / "file-trash.json"
    trash.write_text(json.dumps({"entries": [{"id": "design/desk/main"}]}))
    visible = list_project_chats(ProjectChatList(limit=1))
    assert visible["next_offset"] is None and visible["projects"][0]["branch"] == "test"
    trash.write_text('{"entries":[]}')
    assert len(list_project_chats(ProjectChatList())["projects"]) == 2


def test_part_color_choices_are_pinned_and_view_only(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    run = "a" * 32
    for mode in ["Original colors", "Muted contrast", "Color by occurrence", "Color by mate group"]:
        receipt = viewer_set_view(ViewStyle(run=run, part_colors=mode))
        cmd = json.loads(
            (tmp_path / "desktop" / "commands" / (receipt["command"] + ".json")).read_bytes()
        )
        assert cmd["action"] == "style" and cmd["run"] == run
        assert cmd["style"] == {"part_colors": mode}
    with pytest.raises(ValueError):
        ViewStyle(run=run, part_colors="change CAD")

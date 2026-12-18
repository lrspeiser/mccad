import asyncio

import pytest
from pydantic import ValidationError

from mccad.chat_tools import Context, profile
from mccad.design_workflow import store
from mccad.make_guide import GuideStart, GuideTarget, make_guide_read, publish
from mccad.packages import publish_files, save


@pytest.fixture
def guide(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    root = tmp_path / "v2" / "draft"
    root.mkdir(parents=True)
    parts = {"base": {"part": "base"}, "left": {"part": "pin"}, "right": {"part": "pin"}}
    save(root, "plan.json", {"model": {"occurrences": parts}})
    published = publish_files(root, {"project": "desk", "status": "preview", "revision": "a" * 64})
    target = GuideTarget(project="desk", run=published["run"])
    ctx = Context(project="desk", goal_task="make", viewed_run=target.run)
    path = tmp_path / "session"
    path.mkdir()
    save(path, "context.json", ctx.model_dump())
    server = profile(path)
    data = {
        "purpose": "Trial fit",
        "supplies": ["Calipers"],
        "instructions": [
            {"items": ["part:pin"], "route": "buy", "detail": "Measure the shank diameter."},
            {"items": ["part:base"], "route": "make", "detail": "Cut a test base."},
        ],
        "steps": [
            {
                "title": "Dry fit",
                "items": ["part:pin", "part:base"],
                "action": "Fit both pins.",
                "check": "Check the fit at each end.",
            }
        ],
        "limits": ["Confirm tolerances before cutting."],
    }

    def invoke(name, *args):
        return asyncio.run(server.call_tool(name, {"guide": args[0]} if args else {}))[1]

    assert {tool.name for tool in asyncio.run(server.list_tools())} == {
        "read_make_parts",
        "save_make_guide",
        "revision_read",
        "read_project_workflow",
    }
    return target, ctx, path, invoke, data


def test_pinned_guide_and_quantities(guide):
    target, ctx, path, call, data = guide
    with pytest.raises(Exception, match="Read the current parts"):
        call("save_make_guide", data)
    bill = call("read_make_parts")
    assert [(row["id"], row["quantity"]) for row in bill["items"]] == [
        ("part:base", 1),
        ("part:pin", 2),
    ]
    assert call("save_make_guide", data)["steps"] == 1
    assert make_guide_read(target)["guide"] is None
    publish(ctx, path)
    assert make_guide_read(target)["guide"] == data
    with pytest.raises(ValueError, match="changed"):
        publish(ctx, path)
    with store(target, write=True) as state:
        state["brief_version"] += 1
    assert make_guide_read(target)["stale"] and make_guide_read(target)["guide"] is None


def test_block_wrong_scope_incomplete_or_duplicate_instructions(guide):
    target, ctx, path, call, data = guide
    with pytest.raises(ValidationError):
        GuideStart(**target.model_dump(), confirm=False)
    for change in ({"project": "unrelated"}, {"branch": "other"}):
        with pytest.raises(ValueError):
            make_guide_read(target.model_copy(update=change))
    call("read_make_parts")
    with pytest.raises(Exception, match="exactly once"):
        call("save_make_guide", {**data, "instructions": data["instructions"] * 2})
    with pytest.raises(Exception, match="Missing sourcing"):
        call("save_make_guide", {**data, "instructions": data["instructions"][:1]})
    for ids, error in [(["part:base"], "Missing assembly"), (["invented"], "unique parts-list")]:
        with pytest.raises(Exception, match=error):
            call("save_make_guide", {**data, "steps": [{**data["steps"][0], "items": ids}]})
    with pytest.raises(ValueError, match="No build guide"):
        publish(ctx, path)
    call("save_make_guide", data)
    with store(target, write=True) as state:
        state["review_version"] = 4
    with pytest.raises(ValueError, match="changed"):
        publish(ctx, path)
    assert make_guide_read(target)["guide"] is None

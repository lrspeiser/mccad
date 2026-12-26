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
                "occurrences": ["base", "left", "right"],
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
        "project_sources",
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
            call(
                "save_make_guide",
                {**data, "steps": [{**data["steps"][0], "items": ids, "occurrences": None}]},
            )
    with pytest.raises(ValueError, match="No build guide"):
        publish(ctx, path)
    call("save_make_guide", data)
    with store(target, write=True) as state:
        state["review_version"] = 4
    with pytest.raises(ValueError, match="changed"):
        publish(ctx, path)
    assert make_guide_read(target)["guide"] is None


def test_step_occurrences_and_profile_scope(guide, monkeypatch):
    target, ctx, path, call, data = guide
    profile = {"nozzle_mm": 0.2, "layer_mm": 0.1, "walls": 4, "infill": "15%"}
    monkeypatch.setattr("mccad.make_guide.saved_profile", lambda: profile.copy())
    assert call("read_make_parts")["printer_profile"] == profile
    first = data["steps"][0] | {"occurrences": ["base", "left"], "print_step": True}
    last = first | {"occurrences": ["base", "right"], "print_step": False}
    for ids, message in [
        (None, "exact occurrences"),
        (["base", "base", "left"], "Duplicate"),
        (["base", "unlisted"], "unrelated"),
        (["base"], "at least one"),
    ]:
        with pytest.raises(Exception, match=message):
            call("save_make_guide", data | {"steps": [first | {"occurrences": ids}, last]})
    with pytest.raises(Exception, match="Missing assembly occurrences"):
        call("save_make_guide", data | {"steps": [first]})
    for added in (["right", "right"], ["left"], ["missing"]):
        with pytest.raises(Exception, match="unique additions"):
            call("save_make_guide", data | {"steps": [first, last | {"add_occurrences": added}]})
    with pytest.raises(Exception, match="when printing"):
        call("save_make_guide", data | {"steps": [first | {"add_occurrences": ["base"]}, last]})
    data["steps"] = [first | {"add_occurrences": []}, last | {"add_occurrences": ["right"]}]
    profile["nozzle_mm"] = 0.4
    call("save_make_guide", data)
    publish(ctx, path)
    snapshot = make_guide_read(target)
    assert snapshot["guide"]["steps"][0]["occurrences"] == ["base", "left"]
    assert snapshot["guide"]["steps"][1]["occurrences"] == ["base", "right"]
    assert snapshot["guide"]["steps"][0]["add_occurrences"] == []
    assert snapshot["guide"]["steps"][1]["add_occurrences"] == ["right"]
    old_id = snapshot["guide_id"]
    profile["infill"] = "20%"
    snapshot = make_guide_read(target)
    assert not snapshot["stale"] and snapshot["guide"]
    assert snapshot["guide_id"] != old_id  # previous slice request is invalidated


def test_legacy_guide_requires_explicit_step_refresh(guide):
    target, ctx, path, call, data = guide
    call("read_make_parts")
    call("save_make_guide", data)
    publish(ctx, path)
    with store(target, write=True) as state:
        del state["make_guides"][target.run]["step_scope"]
    result = make_guide_read(target)
    assert result["stale"] and "older guide" in result["stale_reason"]


def test_partial_pages_survive_an_invalid_append(guide):
    target, ctx, path, call, _data = guide
    result = call("read_make_parts")
    assert result["sizing"]["pieces"] == 3
    server = profile(path)

    def part(ids, more, append):
        operation = {
            "title": "Fit pins",
            "action": "Match holes",
            "install": ids,
            "check": "Check seating",
        }
        return asyncio.run(
            server.call_tool(
                "save_make_guide",
                {
                    "section": {
                        "operations": [operation],
                        "instructions": [
                            {"items": ["part:pin"], "route": "buy", "detail": "Check diameter"}
                        ]
                        if append
                        else [],
                    },
                    "append": append,
                    "more": more,
                },
            )
        )[1]

    part(["base", "left"], True, False)
    early = make_guide_read(target)
    assert early["partial"] and not early["guide_id"]
    with pytest.raises(Exception, match="Duplicate additions"):
        part(["left"], False, True)
    assert make_guide_read(target)["guide"] == early["guide"]
    part(["right"], False, True)
    publish(ctx, path)
    final = make_guide_read(target)
    assert not final["partial"] and len(final["guide"]["steps"]) == 2 and final["guide_id"]
    assert final["guide"]["instructions"][0]["route"] == "buy"


@pytest.mark.parametrize("route,stale", [("buy", False), ("print", True)])
def test_first_guide_keeps_only_compatible_bom_suggestions(guide, route, stale):
    target, ctx, path, call, data = guide
    bill = call("read_make_parts")
    with store(target, write=True) as state:
        state["material_reviews"] = {
            target.run: {
                "key": bill["material_key"],
                "groups": [
                    {"items": ["part:base"], "route": "cut"},
                    {"items": ["part:pin"], "route": route},
                ],
            }
        }
    call("save_make_guide", data)
    publish(ctx, path)
    assert make_guide_read(target)["materials_stale"] == stale
    call("read_make_parts")
    call("save_make_guide", data)
    publish(ctx, path)
    assert make_guide_read(target)["materials_stale"]


def test_planned_entry_requires_receiver_and_prior_step(guide):
    from mccad.make_guide import Guide, validate

    target, ctx, path, call, data = guide
    beam = {
        "title": "Place the support",
        "items": ["part:base"],
        "occurrences": ["base"],
        "add_occurrences": ["base"],
        "tools": [],
        "action": "Set the support flat.",
        "check": "Stable.",
    }
    step = dict(
        data["steps"][0],
        add_occurrences=["left", "right"],
        insert_from="-Z",
        action="Insert both pins from below.",
        tools=["Soft-jaw clamp"],
        requires=["base"],
    )
    items = [
        {"id": "part:base", "method": "make", "occurrences": ["base"]},
        {"id": "part:pin", "method": "buy", "occurrences": ["left", "right"]},
    ]

    def verify(*steps):
        validate(Guide.model_validate(dict(data, steps=list(steps))), items)

    verify(beam, step)
    with pytest.raises(ValueError, match="prerequisite"):
        verify(step, beam)
    with pytest.raises(ValueError, match="Starting face"):
        verify(beam, dict(step, insert_from="+Z"))
    with pytest.raises(ValueError, match="receiving part"):
        verify(beam, dict(step, add_occurrences=[]))
    call("read_make_parts")
    call("save_make_guide", dict(data, steps=[beam, step]))
    publish(ctx, path)
    saved = make_guide_read(target)["guide"]["steps"]
    assert saved[0]["tools"] == [] and saved[1]["tools"] == ["Soft-jaw clamp"]
    assert saved[1]["insert_from"] == "-Z"

"""Geometry-independent selection, preview, revision and replay checks."""

import base64
import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from mccad.studio import board
from mccad.studio.assembly_job import collisions


@pytest.fixture
def parts():
    # Same unnamed part used three times. Two are in the same subassembly.
    return [
        {
            "id": key,
            "name": "copy",
            "parents": ["Fixture", "cluster"],
            "ref": 1,
            "box": [-1, -1, z - 1, 1, 1, z + 1],
        }
        for key, z in (("1.1.1", 4), ("1.1.2", 0), ("1.10.1", -4))
    ]


def selection(parts, hits, view="top"):
    stroke = [[2 * math.cos(i * math.pi / 12), 2 * math.sin(i * math.pi / 12)] for i in range(25)]
    cmd = board.Command(op="select", view=view, stroke=stroke, hits=hits)
    return board.rank(parts, {}, cmd)


def test_visible_copy_and_parent(parts):
    pick = selection(parts, {"1.1.1": [40, 40]})
    assert not pick["ambiguous"]
    assert [c["id"] for c in pick["candidates"]] == ["1.1.1", "1.1"]
    assert pick["candidates"][1]["count"] == 2
    assert pick["candidates"][1]["name"] == "cluster"
    state = {"pick": pick, "revision": 0}
    cmd = board.Command(
        op="preview", token=pick["token"], target="1.1", stroke=[[0, 0], [3, 4], [2, 2]]
    )
    edit = board.preview(state, parts, cmd)
    assert edit["distance"] == 5
    assert edit["to"] == [3, 4, 2]
    offsets = board.updated({}, edit)
    assert offsets == {"1.1.1": [3, 4, 0], "1.1.2": [3, 4, 0]}
    assert board.updated(offsets, edit, -1) == {}
    with pytest.raises(ValueError, match="from the circle"):
        board.preview(state, parts, cmd.model_copy(update={"target": "1.10.1"}))


def test_ambiguous_and_open_loop(parts):
    pick = selection(parts, {"1.1.1": [40, 40], "1.1.2": [40, 40]})
    assert pick["ambiguous"]
    with pytest.raises(ValueError, match="Select a part"):
        board.preview({"pick": pick}, parts, board.Command(op="preview", token=pick["token"]))
    with pytest.raises(ValueError, match="visible part"):
        selection(parts, {})
    with pytest.raises(ValueError, match="Close the circle"):
        board.rank(
            parts,
            {},
            board.Command(op="select", stroke=[[i, i] for i in range(9)], hits={"1.1.1": [10, 20]}),
        )


@pytest.mark.parametrize(
    ("view", "expected"), [("top", [3, 4, 0]), ("front", [3, 0, 4]), ("right", [0, 3, 4])]
)
def test_freeze_depth_and_reject_stale_picks(parts, view, expected):
    pick = selection(parts, {"1.1.2": [40, 40]}, view)
    cmd = board.Command(
        op="preview", token=pick["token"], target="1.1.2", view=view, stroke=[[0.5, 0.25], [3, 4]]
    )
    state = {"pick": pick, "revision": 3}
    draft = board.preview(state, parts, cmd)
    assert draft["delta"] == expected
    assert draft["members"] == ["1.1.2"]
    assert draft["parent"] == 3
    for update in ({"token": ""}, {"view": "front" if view == "top" else "top"}):
        with pytest.raises(ValueError, match="Circle again"):
            board.preview(state, parts, cmd.model_copy(update=update))
    with pytest.raises(ValueError, match="assembly has changed"):
        board.edit("", None, state, cmd)


def test_cancel_and_undo():
    edit = {"delta": [1, 2, 3], "members": ["1.1.1"]}
    key = "a" * 32
    state = {
        "title": "Fixture",
        "source": "sample",
        "sha": "test",
        "revision": 1,
        "offsets": board.updated({}, edit),
        "history": [{"edit": edit}],
        "job": {"id": key, "status": "reading"},
    }
    undo = board.Command(op="undo", revision=1)
    with pytest.raises(ValueError, match="Wait"):
        board.edit("", None, state, undo)
    cancel = board.Command(op="cancel", revision=1, token=key)
    assert board.edit("", None, state, cancel)["job"]["status"] == "cancelled"
    result = board.edit("", None, state, undo)
    assert result["revision"] == 2 and result["offsets"] == {} and result["history"] == []
    with pytest.raises(ValidationError):
        board.Command(op="open", source="../file.step")


def test_new_collision_blocked(parts):
    import cadquery as cq

    box = cq.Workplane("XY").box(2, 2, 2).val()
    shapes = [box.translate((0, 0, 4)), box]
    rows = parts[:2]
    original = collisions(rows, shapes, shapes, {}, {"1.1.1"})
    assert original["candidate_pairs"] == 0
    with pytest.raises(ValueError, match="4.00 mm³"):
        collisions(rows, shapes, [box.translate((0, 0, 1)), box], {"1.1.1": [0, 0, -3]}, {"1.1.1"})


def test_bundled_arrow_trials():
    html = Path(board.__file__).with_name("arrow-recorded.html").read_text()
    runs = json.loads(html.split("const runs=", 1)[1].split(";\n", 1)[0])
    assert [r["case"] for r in runs] == ["wheel", "light", "diagonal", "custom"]
    assert [r["count"] for r in runs] == [621, 621, 621, 14]
    assert runs[1]["part"] == runs[2]["part"]
    for trial in runs:
        assert 0 < trial["preview"] < trial["check"]
        assert len(trial["pictures"]) == 4
        for pic in trial["pictures"].values():
            assert base64.b64decode(pic.split(",", 1)[1], validate=True).startswith(b"\x89PNG")
        if trial["case"] == "light":
            assert "Move blocked" in trial["error"]
            assert trial["sha256"] is None and trial["completion"] is None
        else:
            assert trial["completion"] >= trial["check"]
            assert len(trial["sha256"]) == 64
            assert trial["new_invalid"] == [] and trial["max_mm"] < 0.01


def test_click_uses_visible_instance_not_shared_definition(parts):
    cmd = board.Command(op="click", stroke=[[0, 0]], hits={"1.1.1": [1, 1]})
    pick = board.rank(parts, {}, cmd)
    assert pick["kind"] == "click" and not pick["ambiguous"]
    assert [c["id"] for c in pick["candidates"]] == ["1.1.1", "1.1"]
    with pytest.raises(ValueError, match="one visible"):
        board.rank(parts, {}, cmd.model_copy(update={"hits": {"1.1.1": [1, 1], "1.1.2": [1, 1]}}))
    with pytest.raises(ValueError, match="No visible"):
        board.rank(parts, {}, cmd.model_copy(update={"stroke": [[3, 0]]}))


def test_lasso_keeps_visible_parts_beyond_first_five(parts):
    rows = [{**parts[0], "id": f"1.1.{i + 1}"} for i in range(24)]
    hits = {r["id"]: [i + 1, 30] for i, r in enumerate(rows)}
    pick = selection(rows, hits)
    assert pick["ambiguous"]
    assert len(pick["candidates"]) == 24
    assert pick["candidates"][0]["id"] == "1.1.24"
    assert pick["candidates"][-1]["id"] == "1.1.1"


def test_orbit_and_reproject_without_depth_shift(parts):
    t = math.sqrt(0.5)
    axes = [[t, 0, t], [0, 1, 0]]
    click = board.Command(
        op="click", view="orbit", plane=axes, stroke=[[4 * t, 0]], hits={"1.1.1": [1, 1]}
    )
    pick = board.rank(parts, {}, click)
    state = {"pick": pick, "revision": 2}
    cmd = board.Command(
        op="preview",
        token=pick["token"],
        target="1.1.1",
        view="orbit",
        plane=axes,
        stroke=[[4 * t, 0], [4 * t + 3, 4]],
    )
    edit = board.preview(state, parts, cmd)
    assert edit["distance"] == pytest.approx(5)
    assert edit["delta"] == pytest.approx([3 * t, 4, 3 * t])
    assert edit["to"] == pytest.approx([3 * t, 4, 4 + 3 * t])
    turn = cmd.model_copy(
        update={"plane": [[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], "stroke": [[0.0, 4.0], [1.0, 5.0]]}
    )
    with pytest.raises(ValueError, match="Circle again"):
        board.preview(state, parts, turn)
    rotated = board.preview(state, parts, turn.model_copy(update={"reproject": True}))
    assert rotated["delta"] == [1, 0, 1]
    with pytest.raises(ValueError, match="Circle again"):
        board.preview(state, parts, turn.model_copy(update={"reproject": True, "token": "a" * 32}))


@pytest.mark.parametrize(
    "plane", [None, [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]], [[3.0, 0.0, 0.0], [0.0, 1.0, 0.0]]]
)
def test_orbit_requires_two_unit_orthogonal_axes(parts, plane):
    cmd = board.Command(
        op="click", view="orbit", plane=plane, stroke=[[0.0, 0.0]], hits={"1.1.1": [1, 1]}
    )
    with pytest.raises(ValueError, match="projection|orthonormal"):
        board.rank(parts, {}, cmd)


def test_recent_assembly_preference_handles_older_studies_and_missing_sources(
    tmp_path, monkeypatch
):
    import os

    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    for i, count in enumerate([14, 1, None]):
        address = "c" * 31 + str(i)
        folder = board.folder("test_" + str(i))
        folder.mkdir(parents=True)
        board.save(
            folder / "state.json", {"source": address, "sha": address, "title": "file" + str(i)}
        )
        os.utime(folder / "state.json", (100 + i, 100 + i))
        if count is not None:
            directory = tmp_path / "imports" / address
            directory.mkdir(parents=True)
            (directory.with_suffix(".step")).touch()
            (directory / "geometry.bin").touch()
            board.save(directory / "index.json", {"sha256": address, "items": [{}] * count})
    result = board.handle("menu", board.Command(op="list"))
    assert result["boards"] == [["test_1", "file1"], ["test_0", "file0"]]
    assert result["assemblies"] == ["test_0"]


def test_keyboard_undo_pins_preview_verification_and_finished_move():
    key = "b" * 32
    edit = {"id": key, "delta": [1, 2, 3], "members": ["1.1.1"]}
    state = {
        "title": "Widget",
        "source": "sample",
        "sha": "test",
        "revision": 1,
        "offsets": {},
        "draft": edit,
        "history": [{"id": "a" * 32}],
        "job": None,
    }
    command = board.Command(op="undo", revision=1, token=key)
    result = board.edit("", None, state, command)
    assert "draft" not in state and result["revision"] == 1 and len(result["history"]) == 1
    with pytest.raises(ValueError, match="no longer current"):
        board.edit("", None, state, command)
    state["job"] = {"id": key, "status": "reading"}
    assert board.edit("", None, state, command)["job"]["status"] == "cancelled"
    assert len(state["history"]) == 1
    # A worker committed this exact update after the undo key went down.
    state.update(job={"id": key, "status": "ready"}, revision=2, offsets=board.updated({}, edit))
    state["history"].append({"id": key, "edit": edit})
    result = board.edit("", None, state, command)
    assert result["revision"] == 3 and result["offsets"] == {} and len(result["history"]) == 1
    with pytest.raises(ValueError, match="assembly has changed"):
        board.edit("", None, state, command)

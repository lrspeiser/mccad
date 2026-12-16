"""Feature-independent placement fixtures. No example-specific names or materials."""

import json

import pytest
from pydantic import ValidationError

from mccad.studio import board
from mccad.studio.placement import sweep


@pytest.fixture
def action(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    monkeypatch.delenv("MCCAD_PROJECTS", raising=False)
    monkeypatch.delenv("MCCAD_TEAM", raising=False)
    directory = board.folder("boxes")
    directory.mkdir(parents=True)
    data = {
        "sha": "fixture",
        "offsets": {"2": [1, 0, 0]},
        "job": None,
        "revision": 0,
        "title": "boxes",
        "history": [],
        "source": "sample",
    }
    (directory / "state.json").write_text(json.dumps(data))
    asset = board.source_cache("sample")
    asset.mkdir(parents=True)
    rows = [
        {"id": str(i), "box": [x, 0, 0, x + 1, 1, 1], "name": "box", "parents": [], "ref": i}
        for i, x in enumerate([0, 2], 1)
    ]
    (asset / "index.json").write_text(json.dumps({"items": rows, "sha256": "fixture"}))

    def execute(op, **params):
        return board.placement_action(
            board.PlacementRequest(thread="boxes", command={"op": op, **params})
        )

    return execute


def test_study_uses_world_offsets_and_never_commits(action):
    study = action("explore", target="1", range_mm=10, gap_mm=3)
    assert study["baseline"]["gap"] == 2
    assert len(study["options"]) == 440
    assert study["options"][0]["delta"] == [-1, 0, 0]
    assert all(x["delta"][2] == 0 for x in study["options"])
    assert study["qualified"] == sum(row["meets"] for row in study["options"])
    assert action("status")["offsets"] == {"2": [1, 0, 0]}
    assert action("explore", target="1", range_mm=1, gap_mm=100)["qualified"] == 0
    with pytest.raises(ValueError, match="assembly has changed"):
        action("explore", target="1", revision=2)
    with pytest.raises(ValueError, match="existing part"):
        action("explore", target="missing")


def test_path_hits_between_clear_endpoints(action):
    pick = action("click", hits={"1": [1, 1]}, stroke=[[0.5, 0.5]])
    draft = action("preview", token=pick["token"], target="1", stroke=[[0.5, 0.5], [6.5, 0.5]])
    result = action("sweep", token=draft["id"])
    assert result["contacts"] == [{"id": "2", "enter": 2 / 6, "leave": 4 / 6}]
    action("undo", token=draft["id"])
    with pytest.raises(ValueError, match="fresh move"):
        action("sweep", token=draft["id"])
    reverse = sweep(
        [6, 0, 0, 7, 1, 1],
        {"a": [3, 0, 0, 4, 1, 1], "b": [3, 2, 0, 4, 3, 1]},
        {"id": "reverse", "delta": [-6, 0, 0], "distance": 6},
    )
    assert reverse["contacts"] == [{"id": "a", "enter": 2 / 6, "leave": 4 / 6}]


def test_wire_is_part_of_workspace_without_mutating_geometry(action, monkeypatch):
    wire = action("wire", target="1", sink="2", label="Signal")["wires"][0]
    assert action("parts")["wires"] == [wire]
    with pytest.raises(ValueError, match="exists"):
        action("wire", target="2", sink="1", label="Signal")
    with pytest.raises(ValueError, match="two different"):
        action("wire", target="1", sink="1")
    assert action("unwire", token=wire["id"])["wires"] == []
    assert action("status")["revision"] == 0
    with pytest.raises(ValidationError):
        action("open")
    monkeypatch.setenv("MCCAD_TEAM", "1")
    with pytest.raises(ValueError, match="local desktop"):
        action("parts")

"""Intentional pose cues must survive a review without becoming solver evidence."""

import json

import pytest
from pydantic import ValidationError

from mccad.use_scene import UseScene
from mccad.viewer import DesignPreview, viewer_design_preview


def sequence():
    return {
        "caption": "Fold a shelf against its wall",
        "parts": [
            {"shape": "box", "center": [0, 10, -10], "size": [40, 20, 1], "finish": "context"},
            {"shape": "box", "center": [0, 0, 0], "size": [40, 1, 20], "finish": "wood"},
        ],
        "sequence": {
            "phases": [
                {"at": 0, "title": "Lift", "action": "Rotate the bracket."},
                {"at": 70, "title": "Stow", "action": "Rest against the wall."},
            ],
            "moves": [
                {
                    "parts": [1],
                    "start": 5,
                    "end": 70,
                    "axis": "x",
                    "degrees": -90,
                    "pivot": [0, 0, -10],
                }
            ],
        },
    }


def test_scene_round_trip_and_old_projects():
    value = sequence()
    assert UseScene.model_validate(value).model_dump() == value
    del value["sequence"]
    assert UseScene.model_validate(value).model_dump() == value


@pytest.mark.parametrize(
    "patch",
    [
        {"parts": [2]},
        {"parts": [1, 1]},
        {"start": 70},
        {"degrees": 0},
        {"axis": None},
        {"pivot": [1, 2]},
        {"travel": [0, 0, 1000]},
    ],
)
def test_invalid_transform(patch):
    value = sequence()
    value["sequence"]["moves"][0].update(patch)
    with pytest.raises(ValidationError):
        UseScene.model_validate(value)


def test_invalid_phase():
    value = sequence()
    value["sequence"]["phases"][0]["at"] = 20
    with pytest.raises(ValidationError):
        UseScene.model_validate(value)


def test_motion_export_is_readonly(monkeypatch):
    from mccad import viewer

    monkeypatch.setenv("MCCAD_EXECUTABLE", "outpace")

    class Response:
        returncode = 0
        stdout = '{"presentation":"concept_motion","verified_physics":false}'

    def render(args, **kw):
        assert args == ["outpace", "--design-preview"]
        assert json.loads(kw["input"])["movie"] is True
        return Response()

    monkeypatch.setattr(viewer.subprocess, "run", render)
    request = DesignPreview(project="shelf", section="simulate", movie=True)
    assert viewer_design_preview(request)["verified_physics"] is False
    for patch in [
        {"section": "options"},
        {"image": True},
        {"position": 0.5},
        {"show": True},
        {"choice": "lift"},
    ]:
        with pytest.raises(ValueError):
            viewer_design_preview(request.model_copy(update=patch))
    with pytest.raises(ValidationError):
        DesignPreview(project="shelf", section="simulate", position=1.1)

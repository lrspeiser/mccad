import json
import time

import pytest

from mccad.desktop_bridge import Present, desktop_context, desktop_present
from mccad.qualification import publish
from mccad.revisions import Missing


def test_desktop_context_and_signed_viewer_focus(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    assert desktop_context() == {"viewer_open": False}

    def stage(root):
        (root / "assembly.glb").write_bytes(b"glTF")
        return {}

    run = publish("fixture", stage)
    request = Present(handle=run["handle"], highlights=["rail:0"])
    assert desktop_present(request)["viewer_file"] == "assembly.glb"
    path = tmp_path / "desktop" / "present.json"
    first = path.read_bytes()
    assert json.loads(first)["run"] == run["run"]
    assert json.loads(first)["highlights"] == ["rail:0"]

    with pytest.raises(Missing):
        wrong = Present(handle=run["run"] + "." + ("0" * 64))
        desktop_present(wrong)
    assert path.read_bytes() == first

    (path.parent / "selection.json").write_text(
        json.dumps(
            {
                "title": "Fixture",
                "part": "rail:0",
                "offset_mm": [0, 0, 5],
                "updated": time.time(),
            }
        )
    )
    context = desktop_context()
    assert context["viewer_open"] and context["part"] == "rail:0"
    assert context["offset_mm"] == [0, 0, 5]


def test_focus_signed_motion_and_indexed_scenes(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    def stage(root):
        for name in (
            "assembly.glb",
            "wired.glb",
            "trial-wiring.json",
            "trial-wired.glb",
            "trial-travel-witness.glb",
            "setup-1-assembly.glb",
        ):
            (root / name).write_bytes(b"glTF")
        return {}

    handle = publish("fixture", stage)["handle"]
    for scene, expected in [
        ("default", "trial-wired.glb"),
        ("travel_witness", "trial-travel-witness.glb"),
        ("setup_1", "setup-1-assembly.glb"),
    ]:
        response = desktop_present(Present(handle=handle, scene=scene))
        assert response["viewer_file"] == expected
        assert json.loads((tmp_path / "desktop/present.json").read_text()) == response
    with pytest.raises(ValueError, match="no GLB"):
        desktop_present(Present(handle=handle, scene="setup_2"))
    with pytest.raises(ValueError):
        Present(handle=handle, scene="../other.glb")

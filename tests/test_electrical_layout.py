"""Mechanical routing evidence is never terminal or electrical approval."""

import numpy as np
import pytest

from mccad.electrical import AssemblyWiring, model_of, receipt, survey
from mccad.wire_search import Grid


def test_devices_are_not_accessories_or_coincident_copies():
    assert model_of("Kraken X60 Brushless Motor <3>") == "X60"
    assert not model_of("Kraken X44 motor spacer")
    assert not model_of("mount for PDP 2.0")
    rows = [
        {
            "id": f"1.{i}:0",
            "parent": "1",
            "names": ["assembly", name],
            "bounds": [0, 0, 0, 10, 10, 10],
        }
        for i, name in enumerate(["Kraken X44", "Kraken X44", "Orin", "PDP 2.0"])
    ]
    a = survey({"instances": rows})
    assert a["counts"] == {"X44": 1, "PDP2": 1}
    assert a["duplicates"][0]["id"] == "1.1:0"
    assert a["unmatched"][0]["label"] == "Orin"
    assert a["verified_connections"] == 0 and not a["release_ready"]
    assert all(x["evidence"] == "catalog only" for x in a["catalog"])


def test_detour_and_blocked_route():
    grid = Grid.__new__(Grid)
    grid.distance = np.full((22, 22, 22), 30.0)
    free = np.zeros_like(grid.distance, dtype=bool)
    free[1:-1, 1:-1, 1:-1] = True
    free[10, :, :] = False
    start = (2, 5, 5)
    end = (18, 5, 5)
    assert grid.search(start, end, free) is None
    free[10, 14:16, 5] = True
    points = grid.search(start, end, free)
    assert max(points[:, 1]) >= 14
    assert free[tuple(points.T)].all()


def test_wire_assembly_derivative(tmp_path, monkeypatch):
    import cadquery as cq

    from mccad.assembly_edit import AssemblyRevision, read_revision
    from mccad.chat_tools import Placement
    from mccad.electrical import LayoutOptions, wire_placement
    from mccad.imports import install
    from mccad.packages import sha
    from mccad.studio import board

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path / "studio"))
    source_dir = tmp_path / "studio" / "imports"
    source_dir.mkdir(parents=True)
    key = "a" * 32
    source = source_dir / (key + ".step")
    fixture = cq.Assembly(name="Demo")
    fixture.add(cq.Workplane("XY").box(140, 70, 20), name="PDP 2.0")
    fixture.add(cq.Workplane("XY").cylinder(70, 20).translate((200, 0, 20)), name="Kraken X44")
    fixture.add(cq.Workplane("XY").box(375, 125, 10).translate((100, 0, -42)), name="Base")
    fixture.export(str(source))
    digest = install(source)
    pin = Placement(thread="demo", sha=digest, revision=0)
    board.folder(pin.thread).mkdir(parents=True)
    board.save(
        board.folder(pin.thread) / "state.json",
        {"source": key, "sha": digest, "revision": 0, "offsets": {}},
    )
    out = wire_placement(pin, LayoutOptions(action="build", refresh_catalog=False))
    assert out["source"] == digest == sha(source)
    assert not out["release_ready"] and out["verified_connections"] == 0
    assert out["routes"][0]["length_mm"] > 0 and out["additions"]
    item = read_revision(AssemblyRevision(handle=out["handle"]))
    assert item["matches"] == 3 + len(out["additions"])
    assert "wire-review.json" in item["sha256"]
    work = receipt("placement_wiring", out)
    assert work["topic"] == "electrical"
    assert work["wiringRun"] == out["handle"].split(".")[0]
    assert work["wiringSource"] == digest
    with pytest.raises(ValueError):
        AssemblyWiring(source=digest, waypoints=[[1, 2, 3]])

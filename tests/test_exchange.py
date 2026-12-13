"""Small offline STEP tests for assembly import, placement and artifact access."""

import base64
import itertools
import json
import struct

import pytest
from pydantic import ValidationError

from mccad.imports import AssemblyReview, home, install, review
from mccad.packages import Artifact, artifact


def test_exchange_reference(tmp_path, monkeypatch):
    import cadquery as cq

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    part = cq.Solid.makeBox(10, 20, 30)
    assy = cq.Assembly(name="press")
    assy.add(part, name="left", loc=cq.Location((1, 2, 3)))
    assy.add(part, name="right", loc=cq.Location((100, 200, 300), (0, 0, 1), 90))
    path = tmp_path / "example.step"
    assy.export(str(path))
    key = install(path)
    result = review(AssemblyReview(source=key, limit=1))
    assert result["matches"] == 2 and len(result["items"]) == 1
    assert result["summary"]["max_mesh_bounds_error_mm"] < 1e-4
    assert result["summary"]["invalid_occurrences"] == []
    second = review(AssemblyReview(source=key, offset=1))["items"][0]
    assert sorted([second["bounds"], result["items"][0]["bounds"]])[1] == pytest.approx(
        [80, 200, 300, 100, 210, 330]
    )
    data = artifact(Artifact(handle=result["handle"], name="original.glb"))
    raw = base64.b64decode(data["base64"])
    n = struct.unpack_from("<I", raw, 12)[0]
    assert raw[:4] == b"glTF" and len(json.loads(raw[20 : 20 + n])["nodes"]) == 3
    assert (home(key) / "source.step").read_bytes() == path.read_bytes()
    with pytest.raises(ValueError, match="no change recipe"):
        review(AssemblyReview(source=key, variant="mixtape-single"))
    with pytest.raises(ValidationError):
        AssemblyReview(source="../some-file.step")


def test_tray_screen(tmp_path):
    pytest.importorskip("mujoco")
    from mccad.tray import compare

    f = {
        "paths": {"rear-seat": {"start": [-211, -217, 0]}, "front-seat": {"start": [-211, -60, 0]}},
        "ball_mm": 150.114,
    }
    r = compare(tmp_path, f)
    assert r["criterion_met"] and r["cases"][0]["open_both_exited"] < 9
    assert all(row["closed_both_retained"] == 9 for row in r["cases"])
    assert r["cases"][-1]["open_both_exited"] == 9


def test_mixtape_route_reports_blocked_handoff(tmp_path):
    import cadquery as cq

    from mccad.mixtape import probe

    # Obstruction is below the tray but above the belt. Both endpoint
    # checks alone would miss it.
    block = cq.Solid.makeBox(10, 10, 10, (-216, 185, 306))
    r = probe({"instances": []}, tmp_path, [], {"stop": block})
    assert r["paths"]["tray-out"]["after"]["margin_mm"] > 0
    assert r["paths"]["cross-feed"]["after"]["margin_mm"] > 0
    h = r["handoff"]
    assert not h["rigid_clear"] and h["minimum_margin_mm"] < 0
    chain = [
        r["paths"]["tray-out"],
        *h["segments"],
        r["paths"]["cross-feed"],
        r["paths"]["ramp-entry"],
    ]
    assert all(l["end"] == r["start"] for l, r in itertools.pairwise(chain))

import asyncio
import json
import math

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient
from kiutils.board import Board

from examples.eda_fit import board, replay
from mccad.http import app
from mccad.kicad_board import model, parse
from mccad.packages import sha
from mccad.pcb_geometry import board_solid
from mccad.revisions import sign


def test_kicad_fit_replay_tracks_real_copper_and_checked_mount(tmp_path, monkeypatch):
    trace = asyncio.run(replay(tmp_path))
    final = trace["final"]
    assert final["ecad"]["status"] == "clear"
    assert trace["mismatch"]["ecad"]["issues"][0]["overlap_mm3"] == pytest.approx(56)
    folder = tmp_path / "v2" / final["run"]
    fit = json.loads((folder / "ecad-fit.json").read_text())
    assert fit["mounting"][0]["radial_gap_mm"] == pytest.approx(0.15)
    assert fit["mounting"][0]["engagement_mm"] == pytest.approx(1.6)
    assert cq.importers.importStep(str(folder / "assembly.step")).solids().size() == 6
    bare = cq.importers.importStep(str(folder / "board.step")).solids().val()
    assert bare.Volume() == pytest.approx((50 * 35 - math.pi * 1.6**2) * 1.6)
    pcb = Board().from_file(str(folder / "board.kicad_pcb"))
    assert pcb.footprints[0].position.Y == 24
    assert sorted((track.start.Y, track.end.Y) for track in pcb.traceItems) == [(22, 12), (26, 16)]
    monte = trace["moved"]
    assert monte["eda_change"]["pin_net_identity_preserved"]
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "pcb-test")
    index = tmp_path / "v2" / monte["run"] / "manifest.json"
    handle = monte["run"] + "." + sign(monte["run"] + ":" + sha(index))

    async def validate():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer pcb-test"},
        ) as client:
            response = await client.post(
                "/v2/eda/validate",
                json={
                    "handle": handle,
                    "expected": [
                        {"ref": "J1", "side": "back", "pins": {"1": "GND", "2": "SENSOR"}}
                    ],
                },
            )
            assert response.status_code == 200, response.text
            findings = response.json()["validation"]["issues"]
            assert [item["code"] for item in findings] == [
                "footprint_side_mismatch",
                "pin_net_mismatch",
                "pin_net_mismatch",
            ]
            rejected = await client.post(
                "/v2/eda/validate", json={"handle": handle, "expected": [{"ref": "J1", "pins": {}}]}
            )
            assert rejected.status_code == 422

    asyncio.run(validate())


def test_board_keeps_internal_cutouts_and_rejects_open_outline():
    original = board()
    new = original.replace(
        "      (net 1",
        '      (gr_circle (center 12 10) (end 14 10) (layer "Edge.Cuts"))\n      (net 1',
        1,
    )
    parsed = model(parse(new, "kicad_pcb"))
    shape, missing = board_solid(parsed, [0, 0])
    assert not missing
    assert shape.Volume() == pytest.approx((50 * 35 - math.pi * (2**2 + 1.6**2)) * 1.6)
    opening = original.replace(
        "(gr_rect (start 0 0) (end 50 35)", "(gr_line (start 0 0) (end 50 35)", 1
    )
    with pytest.raises(ValueError, match="closed"):
        board_solid(model(parse(opening, "kicad_pcb")), [0, 0])

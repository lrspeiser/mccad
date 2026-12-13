import asyncio
import csv
import math
import shutil

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.harness_route import replay, routing
from mccad.harness_geometry import make_route
from mccad.http import app
from mccad.packages import sha
from mccad.revisions import sign


def test_swept_route_and_cuts_pin_mapping_and_dc(tmp_path, monkeypatch):
    verify = bool(shutil.which("ngspice"))
    trace = asyncio.run(replay(tmp_path, verify=verify))
    route = trace["route"]
    a, b, c = route["harness"]["candidates"]
    assert a["issues"][0]["code"] == "harness_cable_interference"
    assert a["issues"][0]["overlap_mm3"] == pytest.approx(math.pi * 1.5**2 * 8)
    assert b["issues"][0]["code"] == "bend_radius_below_limit"
    assert c["nearest_clearance_mm"] == pytest.approx(1.5)
    assert route["harness"]["selected"] == "clearance"
    assert c["length_mm"] == pytest.approx(51 + 24 - 4 * (8 - 2 * math.pi))
    run = tmp_path / "v2" / route["run"]
    for candidate in (a, b, c):
        assert sha(run / candidate["viewer_file"]) == route["sha256"][candidate["viewer_file"]]
        assert len(cq.importers.importStep(str(run / candidate["step_file"])).solids().vals()) == 9
    cable = cq.importers.importStep(str(run / "harness.step")).solids().val()
    assert cable.Volume() == pytest.approx(c["length_mm"] * math.pi * 1.5**2)
    with (run / "harness-cuts.csv").open() as stream:
        cuts = list(csv.DictReader(stream))
    assert [row["net"] for row in cuts] == ["SENSOR", "GND"]
    assert float(cuts[0]["cut_mm"]) == pytest.approx(c["length_mm"] + 11)
    sim = trace["simulation"]["simulation"]
    assert sim["load_voltage_v"] == pytest.approx(4.9842349147)
    assert sim["wire_drop_v"] == pytest.approx(5 - sim["load_voltage_v"])
    if verify:
        assert sim["ngspice"]["current_a"] == pytest.approx(sim["current_a"], rel=2e-6)

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "harness-test")
    upstream = trace["fit"]["run"]
    handle = (
        upstream + "." + sign(upstream + ":" + sha(tmp_path / "v2" / upstream / "manifest.json"))
    )
    request = routing() | {"handle": handle}
    request["routes"] = request["routes"][2:]
    request["remote"]["pins"] = {"1": "GND", "2": "SENSOR"}

    async def check():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer harness-test"},
        ) as client:
            response = await client.post("/v2/eda/harness", json=request)
            assert response.status_code == 200, response.text
            blocked = response.json()
            assert blocked["harness"]["status"] == "blocked"
            assert [row["code"] for row in blocked["harness"]["candidates"][0]["issues"]] == [
                "pin_net_mismatch"
            ] * 2
            assert "harness-cuts.csv" not in blocked["sha256"]
            denied = await client.post(
                "/v2/analysis/simulation-export",
                json={
                    "handle": blocked["handle"],
                    "supply_wire": "signal",
                    "return_wire": "return_wire",
                    "source_voltage_v": 5,
                    "load_ohm": 15,
                },
            )
            assert denied.status_code == 422 and "Resolve pinout and fit" in denied.text

    asyncio.run(check())


def test_three_dimensional_bends_preserve_tangent_length_and_reject_squeezed_straights():
    v = cq.Vector
    points = [v(0, 0, 0), v(10, 0, 0), v(10, 10, 0), v(10, 10, 10)]
    route, _, bends = make_route(points, v(1, 0, 0), v(0, 0, 1), 3, 2)
    assert route.Length() == pytest.approx(30 - 12 + 3 * math.pi)
    assert len(bends) == 2
    with pytest.raises(ValueError, match="consume"):
        make_route(points, v(1, 0, 0), v(0, 0, 1), 6, 2)
    with pytest.raises(ValueError, match="connector directions"):
        make_route(points, v(0, 1, 0), v(0, 0, 1), 3, 2)

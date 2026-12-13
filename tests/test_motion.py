"""Continuous clearance, inverse dynamics, failure evidence and transport checks."""

import asyncio
import json
import os
import sys
from hashlib import sha256
from math import radians
from zipfile import ZipFile

import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from examples.access_runs import BASE, request
from mccad.http import app
from mccad.motion import gap, sweep
from mccad.revisions import Read, Write, commit, read
from mccad.synthesis import Synthesize, synthesize
from mccad.travel import Motion


def test_rotation_between_snapshots_and_budget():
    case = Synthesize.model_validate(request("lab")).requirement
    box, rack, pivot = case.footprint, case.keepouts[0].box, [-12.5, -12.5]
    assert min(gap(box, pivot, a, rack) for a in [0, radians(90)]) > 20
    assert sweep(box, pivot, 90, rack, 3)["status"] == "overlap"
    assert sweep(box, pivot, -90, rack, 3, budget=0)["status"] == "unresolved"
    previous = 0
    for row in sweep(box, pivot, -90, rack, 3)["intervals"]:
        assert row["from_deg"] == previous and row["gap_bound_mm"] >= 3
        previous = row["to_deg"]
    assert previous == -90
    assert min(gap(box, pivot, radians(-i / 10), rack) for i in range(901)) >= 3


def test_solid_intervals():
    import cadquery as cq

    from mccad.travel_check import check_pairs

    body = cq.Solid.makeBox(4, 4, 4)
    pieces = {"a": body, "b": cq.Solid.makeBox(1, 1, 1, (20, 1, 1))}
    job = {"moving": ["a"], "joint": {"kind": "slide", "axis": [1, 0, 0], "travel_mm": 100}}
    motion = Motion.model_validate(job)
    assert check_pairs(pieces, ["a"], motion, budget=3)["status"] == "unresolved"
    result = check_pairs(pieces, ["a"], motion)
    assert result["witness"]["overlap_mm3"] == pytest.approx(1)
    for bad in [
        {"frame": "a"},
        {"moving": []},
        {"moving": ["a", "a"]},
        {"joint": job["joint"] | {"axis": [0, 0, 2]}},
    ]:
        with pytest.raises(ValidationError):
            Motion.model_validate(job | bad)
    job["joint"] = {"kind": "hinge", "axis": [0, 1, 0], "pivot_mm": [0, 0, 0], "travel_deg": -322}
    result = check_pairs(pieces, ["a"], Motion.model_validate(job))
    assert result["status"] == "clear"
    previous = 0
    for row in result["pairs"][0]["intervals"]:
        assert row["from"] == previous and row["gap_bound_mm"] >= 0.5
        previous = row["to"]
    assert previous == -322
    job["keepouts"] = [{"name": "room", "origin_mm": [-4, -4, -4], "size_mm": [12, 12, 12]}]
    assert check_pairs(pieces, ["a"], Motion.model_validate(job))["status"] == "blocked"


def test_public_motion_packages():
    folder = BASE / "results"
    results = json.loads((folder / "comparison.json").read_text())
    trials = results["laptop"]["trials"]
    assert [r["status"] for r in trials] == ["blocked"] * 6 + ["clear"]
    assert trials[-2]["witness"]["gap_mm"] == pytest.approx(3.228, abs=0.001)
    assert trials[-1]["offset_mm"] == 80 and trials[-1]["lower_bound_mm"] >= 5
    for key, row in [(k, results[k]) for k in ["lab", "robot", "slide"]] + [
        ("laptop-50", trials[0]),
        ("laptop-80", trials[-1]),
    ]:
        path = folder / f"{key}.zip"
        assert sha256(path.read_bytes()).hexdigest() == row["archive_sha256"]
        with ZipFile(path) as z:
            for member, h in json.loads(z.read("manifest.json"))["sha256"].items():
                assert sha256(z.read(member)).hexdigest() == h
            report = json.loads(z.read("motion.json"))
            assert len(report["poses"]) == 3
            assert report["dynamics"]["samples"] == 203
            assert max(r["com_error_mm"] for r in report["poses"]) < 1e-4
            if key == "slide":
                assert not any(p["interferences"] for p in report["poses"])
                assert report["witness"]["at"] == 18.75
            if key == "lab":
                assert report["access_gap_mm"] == 5 and report["radial_clearance_mm"] == 0.25
                assert report["travel_deg"] == -90
                failed = json.loads(z.read("decision.json"))["attempts"][0]
                assert failed["failed"] == ["sweep_failures"]
                assert failed["motion"]["blocked"]["sample_rack"][
                    "actual_overlap_mm3"
                ] == pytest.approx(857.25)


@pytest.mark.motion
def test_motion_transports(tmp_path, monkeypatch):
    pytest.importorskip("mujoco")
    from mccad.dynamics import replay

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")
    job = request("slide")
    rev = commit(Write.model_validate(job["write"]))
    req = {"project": "transport", "revision": rev["revision"], "motion": job["motion"]}

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer test"},
        ) as api:
            result = await api.post("/v2/motion", json=req)
            assert result.status_code == 200, result.text
            data = result.json()
            assert "MOTION_BLOCKED" in data["warnings"]
            assert data["motion"]["moving"] == ["foot", "sensor"]
            assert data["motion"]["witness"]["overlap_mm3"] == pytest.approx(33)
            bad = job["motion"] | {"frame": "fake"}
            assert (await api.post("/v2/motion", json=req | {"motion": bad})).status_code == 422
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as agent:
            await agent.initialize()
            up = job["motion"] | {"joint": {"kind": "slide", "axis": [0, 0, 1], "travel_mm": 100}}
            reply = await agent.call_tool("design_motion", {"request": req | {"motion": up}})
            assert not reply.isError, reply.content
            return reply.structuredContent

    manifest = asyncio.run(exercise())
    assert manifest["motion"]["status"] == "clear"
    assert read(Read(project="transport"))["revision"] == rev["revision"]
    root = tmp_path / "v2" / manifest["run"]
    sim = replay(root)
    mass = (160 * 2700 + 72 * 1200) * 1e-9
    assert sim["ideal_peak_abs"] == pytest.approx(mass * (9.80665 + 10 / 3**0.5 * 0.1 / 0.5**2))
    (root / "part-foot.stl").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        replay(root)


@pytest.mark.motion
def test_cover_speed_limit(tmp_path, monkeypatch):
    pytest.importorskip("mujoco")
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    job = request("lab")
    job["requirement"].update(duration_s=0.5, max_ideal_torque_nm=0.025)
    result = synthesize(Synthesize.model_validate(job | {"max_attempts": 2}))
    assert result["bundle"] is None
    assert result["attempts"][1]["failed"] == ["ideal_torque_nm"]
    assert result["attempts"][1]["motion"]["dynamics"]["ideal_peak_abs"] == pytest.approx(
        4 * 0.01439445677
    )

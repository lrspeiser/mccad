"""A chosen joint must survive screening, solid readback, independent physics and gauging."""

import asyncio
import csv
import hashlib
import json
import os
import sys
from math import hypot
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.fastener_loads import group
from mccad.http import app
from mccad.inspection import Inspect, Reading, evaluate, inspect
from mccad.packages import ConflictFile
from mccad.patterns import batches
from mccad.splice import RIVETS, Splice, stack_checks
from mccad.synthesis import Synthesize, rank, synthesize

BASE = Path("examples/splice")
OUT = BASE / "results"


def request(name="robot"):
    return Synthesize.model_validate_json((BASE / f"{name}.json").read_bytes())


def test_catalog_intervals():
    spec = request().requirement
    assert len(RIVETS) == 10
    for r in RIVETS.values():
        assert r.series.hole_in[0] * 25.4 < r.drill_mm < r.series.hole_in[1] * 25.4
        assert r.series.body_in[1] * 25.4 <= r.body_mm < r.drill_mm
    fastener = RIVETS["AD64ABS"]
    assert fastener.series.shear_n == 1401

    def failed(**changes):
        return {
            row.name
            for row in stack_checks(spec.model_copy(update=changes), 3.175, fastener)
            if not row.evidence()["passed"]
        }

    assert not failed()
    assert "grip_max_mm" in failed(upper_mm=3.175)
    assert "grip_max_mm" not in failed(upper_mm=3.175, sheet_tolerance_mm=0)
    assert "registration_mm" in failed(mismatch_mm=0.04)
    assert "hole_min_mm" in failed(hole_tolerance_mm=0.06)
    assert "blind_space_mm" in failed(blind_space_mm=8)
    assert "nose_radius_mm" in failed(tool_radius_mm=4)
    for extra in [{"max_count": 2}, {"loads": [{"fx_n": 0, "fy_n": 0}]}, {"upper_mm": 1.1111}]:
        with pytest.raises(ValidationError):
            Splice.model_validate(spec.model_dump() | extra)


def test_screen_no_geometry_and_reference_forces(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    job = request()
    spec = job.requirement
    report = synthesize(job.model_copy(update={"screen_only": True}))
    assert report["screen"]["evaluated"] == 14240 and not list(tmp_path.iterdir())
    assert report["screen"]["shortlist"][0]["parameters"]["overlap_mm"] == 40
    for index, (_, _, points, peak, *_) in enumerate(batches(spec)):
        if index % 19 == 0:
            cases = [
                group(
                    [pt for i, pt in enumerate(points) if i != j],
                    [0, spec.width_mm / 2],
                    [f.fx_n, f.fy_n],
                )
                for j in range(-1, len(points))
                for f in spec.loads
            ]
            assert peak == pytest.approx(max(row["peak_n"] for row in cases))
    impossible = spec.model_copy(update={"blind_space_mm": 0.1})
    result = synthesize(job.model_copy(update={"requirement": impossible}))
    assert result["outcome"] == "no_screen_match" and result["bundle"] is None
    assert not list(tmp_path.iterdir())


@pytest.mark.metal
def test_pattern_metal():
    pytest.importorskip("mlx.core")
    for key in ("robot", "duct"):
        spec = request(key).requirement
        assert rank(spec)[1] == rank(spec.model_copy(update={"backend": "metal"}))[1]


def test_splice_packages():
    data = json.loads((OUT / "comparison.json").read_text())
    for label in ["pair", "redundant", "robot", "duct"]:
        row = data[label]
        path = OUT / f"{label}.zip"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["archive_sha256"]
        with ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            assert set(manifest["sha256"]) | {"manifest.json"} == set(z.namelist())
            for name, h in manifest["sha256"].items():
                assert hashlib.sha256(z.read(name)).hexdigest() == h
            p = row["design"]
            assert manifest["solids"] == p["count"] + 2
            assert manifest["interference_count"] == 0 and not manifest["warnings"]
            report = json.loads(z.read("fit.json"))
            assert report["dxf_verified"] and report["registration_mm"] < 1e-6
            assert not report["violations"]
            assert report["screen_peak_n"] == pytest.approx(p["screen_peak_n"])
            sequence = json.loads(z.read("sequence.json"))
            assert set(sequence["tracks"]) == set(json.loads(z.read("plan.json"))["placements"])
            buy = list(csv.DictReader(z.read("buy.csv").decode().splitlines()))
            quantity = json.loads(z.read("brief.json"))["requirement"]["quantity"]
            assert int(buy[1]["quantity"]) == quantity * p["count"]
            assert buy[1]["price_usd_cents"] == "" and buy[1]["sku"] == p["rivet"]
            assert z.read("layout.svg") == (OUT / f"{label}-layout.svg").read_bytes()
            ET.fromstring(z.read("layout.svg"))
            assert manifest["sha256"]["assembly.step"].encode() in z.read("layout.svg")
            assert row["ratio"] >= row["strength_target"]
            assert not manifest["splice"]["hardware_qualified"]
            plan = json.loads(z.read("inspection.json"))
            assert plan["assembly_sha256"] == manifest["sha256"]["assembly.step"]
            assert len(plan["dimensions"]) == p["count"] * 8
            assert len(plan["rules"]) == p["count"] * 7
    assert data["robot"]["parent"] == data["redundant"]["revision"]
    assert data["redundant"]["parent"] == data["pair"]["revision"]
    assert data["pair"]["design"]["count"] == 2
    assert data["robot"]["attempts"][0]["failed"] == ["strength_ratio"]
    assert data["robot"]["attempts"][0]["id"] == data["redundant"]["selected"]
    assert data["robot"]["design"]["overlap_mm"] == 44
    assert data["duct_7mm"]["status"] == "no_screen_match"


def test_gauge_bounds():
    with ZipFile(OUT / "robot.zip") as z:
        plan = json.loads(z.read("inspection.json"))
    m = {k: Reading(mm=v, uncertainty_mm=0.001) for k, v in plan["dimensions"].items()}
    assert evaluate(plan, m)["status"] == "within_limits"
    for shift, status in [(0.01, "uncertain"), (0.08, "outside_limits")]:
        shifted = m | {"lower_0_x": Reading(mm=m["lower_0_x"].mm + shift, uncertainty_mm=0.001)}
        result = evaluate(plan, shifted)
        assert result["status"] == status
        assert [r["name"] for r in result["results"] if r["status"] != "within_limits"] == [
            "registration_0"
        ]
    assert evaluate(plan, {})["status"] == "incomplete"
    with pytest.raises(ValueError, match="unknown"):
        evaluate(plan, {"bogus": m["lower_0_x"]})


@pytest.mark.fea
def test_raw_two_mesh_replay(tmp_path):
    pytest.importorskip("gmsh")
    pytest.importorskip("skfem")
    from mccad.splice_fea import simulate

    with ZipFile(OUT / "robot.zip") as z:
        for name in ("splice.json", "part-lower.step", "part-upper.step"):
            (tmp_path / name).write_bytes(z.read(name))
        target = json.loads(z.read("elastic.json"))
    result = simulate(tmp_path)
    assert result["peak_pin_n"] == pytest.approx(target["peak_pin_n"], rel=0.005)
    assert result["fine"]["dofs"] > result["coarse"]["dofs"]
    for resolution in ("coarse", "fine"):
        rows = result[resolution]["cases"]
        assert len(rows) == 10 and {r["removed"] for r in rows} == set(range(-1, 4))
        for row in rows:
            assert max(row["errors"].values()) < 1e-6
            pins = row["upper_pin_reactions_n"]
            assert len(pins) == (4 if row["removed"] < 0 else 3)
            assert f"pin_{row['removed']}" not in pins
            assert np.allclose(
                np.sum(list(pins.values()), axis=0), -np.array(row["applied_n"]), atol=1e-5
            )
            assert row["peak_pin_n"] == pytest.approx(max(hypot(*v) for v in pins.values()))
    # A second solve with half the loads must give half the elastic response.
    meta = json.loads((tmp_path / "splice.json").read_text())
    for f in meta["requirement"]["loads"]:
        f["fy_n"] /= 2
        f["fx_n"] /= 2
    (tmp_path / "splice.json").write_text(json.dumps(meta))
    scaled = simulate(tmp_path)
    for k in ("peak_pin_n", "peak_vm_mpa", "max_motion_mm"):
        assert scaled[k] == pytest.approx(result[k] / 2, rel=1e-5)
    (tmp_path / "part-lower.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed plate"):
        simulate(tmp_path)


@pytest.mark.fea
def test_agent_inspection(tmp_path, monkeypatch):
    pytest.importorskip("gmsh")
    pytest.importorskip("skfem")
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")
    job = request()
    spec = job.requirement.model_copy(update={"check_rivet_loss": False, "min_strength_ratio": 2.5})
    submitted = job.model_copy(update={"requirement": spec, "parallel_trials": 1}).model_dump()

    async def run():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://localhost",
            headers={"authorization": "Bearer test"},
        ) as api:
            response = await api.post("/v2/synthesize", json=submitted)
            assert response.status_code == 200, response.text
            bundle = response.json()["bundle"]
            root = tmp_path / "v2" / bundle["run"]
            plan = json.loads((root / "inspection.json").read_text())
            values = {k: {"mm": v, "uncertainty_mm": 0.001} for k, v in plan["dimensions"].items()}
            item = {
                "handle": bundle["handle"],
                "basis": "simulated",
                "sample": "test",
                "readings": values,
            }
            passed = (await api.post("/v2/inspect", json=item)).json()
            assert passed["status"] == "within_limits" and not passed["hardware_qualified"]
            assert passed["assembly_sha256"] == bundle["sha256"]["assembly.step"]
            assert (
                await api.post("/v2/inspect", json=item | {"basis": "guessed"})
            ).status_code == 422
            assert (
                await api.post("/v2/inspect", json=item | {"handle": "0" * 32 + "." + "0" * 64})
            ).status_code == 404
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as agent:
            await agent.initialize()
            values["upper_0_x"]["mm"] += 0.09
            response = await agent.call_tool("design_inspect", {"request": item})
            assert not response.isError, response.content
            assert response.structuredContent["status"] == "outside_limits"
            assert response.structuredContent["basis"] == "simulated"
        (root / "inspection.json").write_text("{}")
        with pytest.raises(ConflictFile):
            inspect(Inspect.model_validate(item))

    asyncio.run(run())

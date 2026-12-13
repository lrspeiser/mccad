import asyncio
import json
from hashlib import sha256
from xml.etree import ElementTree

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.structural_bench import analysis, closed_form, replay
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.http import app
from mccad.imports import install


@pytest.fixture
def solver():
    pytest.importorskip("gmsh")
    pytest.importorskip("skfem")


@pytest.mark.fea
def test_native_static_elasticity_solves_real_revisions(tmp_path, solver):
    trace = asyncio.run(replay(tmp_path))
    for phase, thickness in (("initial", 6), ("revised", 12)):
        entry = trace[phase]
        root = tmp_path / "v2" / entry["run"]
        report = json.loads((root / "analysis-result.json").read_text())
        assert len(report["loads"]) == 2
        payload = trace[f"{phase}_payload"]
        fine = payload["fine"]
        assert -fine["mean_region_displacement_mm"]["tip"][2] == pytest.approx(
            closed_form(thickness), rel=0.03
        )
        assert fine["reaction_n"] == pytest.approx([0, 0, 80], abs=1e-6)
        assert max(fine["checks"].values()) < 2e-5
        assert fine["sampled_von_mises_peak_mpa"] > 0
        assert 0 < payload["relative_change"]["displacement_max_mm"] < 0.01
        for name, digest in entry["sha256"].items():
            assert sha256((root / name).read_bytes()).hexdigest() == digest
        assert '"clamp"' in (root / "fine.msh").read_text()
        assert '"tip"' in (root / "fine.msh").read_text()
        grid = ElementTree.parse(root / fine["vtu"]).find("UnstructuredGrid/Piece")
        assert int(grid.attrib["NumberOfCells"]) > 100
        assert grid.find("PointData/DataArray").attrib["Name"] == "displacement_mm"
        assert grid.find("CellData/DataArray").attrib["Name"] == "sampled_von_mises_MPa"


@pytest.mark.fea
def test_exchange_pressure_and_reject_changed_plan_over_http(tmp_path, monkeypatch, solver):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "static-test")
    assembly = cq.Assembly(name="test_fixture")
    assembly.add(cq.Solid.makeBox(120, 30, 12), name="arm", loc=cq.Location((30, -12, 7)))
    step = tmp_path / "fixture.step"
    assembly.export(str(step))
    exchange = export_cad(ExportCAD(source=install(step)))
    request = analysis("unused")
    request["source"] = {"kind": "exchange", "handle": exchange["handle"]}
    request["occurrence"] = exchange["items"][0]["id"]
    request["regions"]["clamp"]["point_mm"] = [30, 3, 13]
    request["regions"]["tip"]["point_mm"] = [150, 3, 13]
    request["loads"] = [
        {
            "id": "pressure",
            "actions": [{"kind": "pressure", "region": "tip", "compression_mpa": 1}],
            "max_displacement_mm": 0.1,
        }
    ]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer static-test"},
        ) as client:

            async def post(operation, body):
                response = await client.post(f"/v2/analysis/{operation}", json=body)
                assert response.status_code == 200, response.text
                return response.json()

            plan = await post("plan", request)
            run = await post("run", {"plan": plan["handle"]})
            result = await post("result", {"handle": run["handle"], "load": "pressure"})
            load = result["loads"][0]
            assert load["status"] == "within_limits"
            assert load["fine"]["reaction_n"] == pytest.approx([360, 0, 0], abs=1e-6)
            assert load["fine"]["mean_region_displacement_mm"]["tip"][0] == pytest.approx(
                -120 / 69000, rel=0.02
            )
            (tmp_path / "v2" / plan["run"] / "analysis-part.step").write_text("changed")
            rejected = await client.post("/v2/analysis/run", json={"plan": plan["handle"]})
            assert rejected.status_code == 422 and "changed" in rejected.text

    asyncio.run(exercise())

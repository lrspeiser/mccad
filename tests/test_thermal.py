import asyncio
from xml.etree import ElementTree

import cadquery as cq
import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient

from examples.project_setup import verified_file
from examples.thermal_bench import LENGTH_MM, WIDTH_MM, analysis, closed_form, replay
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.delivery import FabricationPacket, collect_evidence
from mccad.http import app
from mccad.imports import install
from mccad.packages import sha
from mccad.revisions import sign


@pytest.fixture
def solver():
    pytest.importorskip("gmsh")
    pytest.importorskip("skfem")


@pytest.mark.fea
def test_heat_flow_in_checked_native_revisions_and_evidence(tmp_path, monkeypatch, solver):
    trace = asyncio.run(replay(tmp_path))
    for tag, thickness in (("initial", 8), ("revised", 16)):
        bundle = trace[tag]
        with np.load(verified_file(tmp_path, bundle, "thermal-fine.npz")) as fields:
            flux = fields["heat_flux_w_m2"]
            assert np.allclose(flux[:, 0], -1e6 / (WIDTH_MM * thickness), rtol=1e-9)
            assert np.max(np.abs(flux[:, 1:])) < 1e-6
        vtu = ElementTree.parse(verified_file(tmp_path, bundle, "thermal-field.vtu"))
        grid = vtu.find("UnstructuredGrid/Piece")
        assert grid.find("PointData/DataArray").attrib["Name"] == "temperature_C"
        cell = grid.find("CellData/DataArray")
        assert cell.attrib["Name"] == "heat_flux_W_m2"
        assert cell.attrib["NumberOfComponents"] == "3"
        result = trace[f"{tag}_result"]
        assert result["fine"]["heat_balance"]["imbalance_w"] < 1e-10
        assert result["coarse"]["nodes"] < result["fine"]["nodes"]
    assert trace["internal_result"]["fine"]["max_temperature_c"] == pytest.approx(23.125, abs=0.07)
    assert trace["internal_result"]["fine"]["heat_balance"]["thermostat_out_w"] == pytest.approx(2)
    evidence = trace["engineering_evidence"]
    assert evidence["record"]["scope"] == {"kind": "occurrence", "id": "spreader"}
    assert (
        evidence["sha256"]["thermal-field.vtu"] == trace["revised"]["sha256"]["thermal-field.vtu"]
    )
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    def handle(tag):
        run = trace[tag]["run"]
        manifest = sha(tmp_path / "v2" / run / "manifest.json")
        return run + "." + sign(run + ":" + manifest)

    assembled = tmp_path / "packet"
    assembled.mkdir()
    for tag, status in (("initial", "over_limit"), ("revised", "within_limits")):
        case = trace[f"{tag}_result"]
        request = FabricationPacket(
            source=case["inputs"]["source"],
            profile="mill_review",
            drawings=handle(tag),
            bom=handle(tag),
            required_evidence=["thermal"],
            evidence={"thermal": handle(tag)},
        )
        issues = []
        attached = collect_evidence(request, case["source"], assembled, issues)
        assert attached[0]["status"] == status
        assert sha(assembled / "thermal-result.json") == trace[tag]["sha256"]["thermal-result.json"]
        assert [issue["id"] for issue in issues] == (
            ["engineering_case_unresolved"] if tag == "initial" else []
        )
        if tag == "initial":
            mismatched = request.model_copy(update={"evidence": {"thermal": handle("revised")}})
            with pytest.raises(ValueError, match="different project, branch or revision"):
                collect_evidence(mismatched, case["source"], assembled, [])


@pytest.mark.fea
def test_translated_import_and_invalid_thermal_inputs_over_http(tmp_path, monkeypatch, solver):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "thermal-test")
    assembly = cq.Assembly(name="test_fixture")
    assembly.add(cq.Solid.makeBox(LENGTH_MM, WIDTH_MM, 16), name="bar", loc=cq.Location((5, 4, 7)))
    step = tmp_path / "fixture.step"
    assembly.export(str(step))
    exchange = export_cad(ExportCAD(source=install(step)))
    request = analysis(
        {"kind": "exchange", "handle": exchange["handle"]}, exchange["items"][0]["id"]
    )
    request["regions"]["cold"]["point_mm"] = [5, 14, 15]
    request["regions"]["hot"]["point_mm"] = [65, 14, 15]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer thermal-test"},
        ) as client:

            async def post(operation, body, *, expected=200):
                response = await client.post(f"/v2/analysis/thermal/{operation}", json=body)
                assert response.status_code == expected, response.text
                return response.json() if expected == 200 else response.text

            no_sink = request | {
                "regions": {"hot": request["regions"]["hot"]},
                "boundaries": [request["boundaries"][1]],
            }
            assert "THERMAL_NO_SINK" in await post("plan", no_sink, expected=422)
            plan = await post("plan", request)
            run = await post("run", {"plan": plan["handle"]})
            result = await post("result", {"handle": run["handle"]})
            assert result["summary"]["max_temperature_c"] == pytest.approx(
                closed_form(16), abs=1e-6
            )
            assert result["source"]["step_sha256"] == exchange["sha256"]["assembly.step"]

            conflict = request | {
                "regions": {
                    "cold": request["regions"]["cold"],
                    "top": {"point_mm": [35, 14, 23], "outward": [0, 0, 1]},
                },
                "boundaries": [
                    {"kind": "temperature", "region": "cold", "temperature_c": 20},
                    {"kind": "temperature", "region": "top", "temperature_c": 30},
                ],
            }
            conflicting = await post("plan", conflict)
            explanation = await post("run", {"plan": conflicting["handle"]}, expected=422)
            assert "conflicting values on shared nodes" in explanation

            verified_file(tmp_path, plan, "analysis-part.step").write_text("changed")
            explanation = await post("run", {"plan": plan["handle"]}, expected=422)
            assert "changed" in explanation

    asyncio.run(exercise())

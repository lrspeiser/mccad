import asyncio
import hashlib
import json
import os
import sys

import ezdxf
import pytest
from httpx import ASGITransport, AsyncClient
from kiutils.board import Board
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.api import Build, build
from mccad.http import app
from mccad.study import Study


def test_http_and_exports(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")

    async def exercise():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/v1/catalog")).status_code == 401
            client.headers.update({"authorization": "Bearer test"})
            assert (await client.get("/v1/catalog")).status_code == 200
            assert (
                await client.post("/v1/screen", json={"study": {"bogus": 0}})
            ).status_code == 422
            assert (await client.post("/v1/screen", json={"study": {}})).json()["summary"][
                "feasible"
            ] == 504
            manifest = (await client.post("/v1/build", json={"study": {}})).json()
            run = manifest["run"]
            root = tmp_path / run
            assert len((root / "candidates.jsonl").read_text().splitlines()) == 1248
            for name, sha in manifest["sha256"].items():
                data = (await client.get(f"/v1/artifacts/{run}/{name}")).content
                assert hashlib.sha256(data).hexdigest() == sha
            assert (await client.get(f"/v1/artifacts/{run}/secret")).status_code == 404
            assert (await client.get("/")).status_code == 404
            return root

    root = asyncio.run(exercise())
    geo = json.loads((root / "geometry.json").read_text())
    assert geo["assembly_solids"] == 2
    assert geo["step_volume_mm3"] == pytest.approx(4060)
    dxf = ezdxf.readfile(root / "profile.dxf")
    assert dxf.units == 4 and len(dxf.modelspace()) == 8
    pcb = Board().from_file(str(root / "divider.kicad_pcb"))
    assert len(pcb.footprints) == 5 and len(pcb.traceItems) == 4
    assert [[pad.net.name for pad in fp.pads] for fp in pcb.footprints] == [
        ["vin", "sense"],
        ["sense", "0"],
        ["vin"],
        ["sense"],
        ["0"],
    ]
    assert "R1 vin sense 4700\nR2 sense 0 4700" in (root / "divider.cir").read_text()


@pytest.mark.parametrize("family", ["plate", "tee", "channel", "box"])
def test_shapes(family):
    from mccad.geometry import build_solid
    from mccad.study import enumerate_parts

    p = next(enumerate_parts(Study(families=[family])))
    solid = build_solid(p, 140).val()
    assert solid.Volume() == pytest.approx(140 * p.section()[0])


@pytest.mark.fea
def test_fea(tmp_path, monkeypatch):
    pytest.importorskip("skfem")
    pytest.importorskip("gmsh")
    from mccad.fea import simulate

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    m = build(Build(study=Study(), verify_fea=True))
    fea = m["fea"]
    assert fea["fine"]["dofs"] > fea["coarse"]["dofs"]
    assert 0.37 < fea["fine"]["tip_mm"] < 0.42
    assert fea["within_2pct_mesh_target"] and fea["fine_within_tip_limit"]
    root = tmp_path / m["run"]
    (root / "carrier.step").write_bytes(b"stale")
    with pytest.raises(ValueError, match="STEP"):
        simulate(root)


def test_stdio(tmp_path):
    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.mcp"],
            env={**os.environ, "MCCAD_OUT": str(tmp_path)},
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            assert {tool.name for tool in (await client.list_tools()).tools} == {
                "catalog_list",
                "assembly_review",
                "assembly_match",
                "assembly_layout",
                "assembly_sweep",
                "assembly_job_start",
                "assembly_job_query",
                "assembly_job_cancel",
                "qualification_gate",
                "qualification_replay",
                "assembly_edit",
                "assembly_revision",
                "equipment_catalog",
                "design_synthesize",
                "design_motion",
                "design_inspect",
                "study_screen",
                "candidate_build",
                "revision_write",
                "revision_read",
                "design_schema",
                "revision_build",
                "enclosure_sweep",
                "artifact_read",
            }
            data = {"request": {"study": {}}}
            response = await client.call_tool("study_screen", data)
            assert not response.isError
            assert response.structuredContent["summary"]["evaluated"] == 1248
            artifact = await client.call_tool("candidate_build", data)
            assert not artifact.isError
            assert (tmp_path / artifact.structuredContent["run"] / "assembly.step").is_file()

    asyncio.run(exercise())


def test_spice(tmp_path, monkeypatch):
    import shutil

    if not shutil.which("ngspice"):
        pytest.skip("ngspice optional")
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    result = build(Build(study=Study(), verify_spice=True))
    assert result["spice"]["sense_v"] == pytest.approx(1.612115, abs=1e-5)


def test_http_contract():
    from pathlib import Path

    from mccad.contract import definition

    doc = definition()
    assert set(doc["paths"]) == {r.path for r in app.routes}
    assert json.loads(Path("docs/openapi.json").read_text()) == doc


def test_saved_cases():
    from pathlib import Path
    from zipfile import ZipFile

    root = Path("examples")
    reports = json.loads((root / "verified-front.json").read_text())
    front = json.loads((root / "result/front.json").read_text())
    assert len(reports) == len(front) == 20
    with ZipFile(root / "step-cases.zip") as archive:
        for report, expected in zip(reports, front, strict=True):
            assert report["id"] == expected["id"]
            prefix = report["id"] + "/"
            assert json.loads(archive.read(prefix + "candidate.json")) == expected
            case = json.loads(archive.read(prefix + "case.json"))
            sha = hashlib.sha256(archive.read(prefix + "carrier.step")).hexdigest()
            assert case["step_sha256"] == report["step_sha256"] == sha
            for key, value in json.loads(archive.read(prefix + "fea.json")).items():
                assert report[key] == value

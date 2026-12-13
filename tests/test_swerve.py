"""Drive base handoff across the real HTTP and MCP tools. No network or vendor data required."""

import asyncio
import base64
import csv
import json
import os
import sys
from zipfile import ZipFile

import ezdxf
import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.http import app
from mccad.inspection import Inspect, inspect
from mccad.packages import (
    BLOCK,
    Artifact,
    ConflictFile,
    artifact,
    authenticated_block,
    index_large_files,
    materialize,
    sha,
)
from mccad.revisions import Custom, Materialize, Read, Write, commit, prepare, read
from mccad.swerve import Swerve, axes, blanks, stress
from mccad.synthesis import Synthesize, rank, synthesize
from mccad.wcp import install


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")
    monkeypatch.setenv("MCCAD_WCP_DIR", str(tmp_path / "vendor"))


def request(**overrides):
    return {"project": "drive", "requirement": {"kind": "swerve_base.v1", **overrides}}


def test_candidates_and_faults():
    s = Swerve(kind="swerve_base.v1")
    choices, summary = rank(s)
    assert summary["evaluated"] == 3 and summary["rejected_by"] == {"sag_mm": 2}
    p = choices[0].parameters
    assert p["tube"] == "WCP-0922" and choices[0].score[0] == pytest.approx(3763.71260)
    assert axes(p)["fr"]["forward_m"] == 0.254 and axes(p)["fr"]["left_m"] == -0.254
    load = stress(s, p)
    assert load["sag_mm"] == pytest.approx(0.409346623)
    assert len(load["load_cases"]) == 11
    assert load["peak_n"] > load["load_cases"][0]["peak_n"]
    assert not synthesize(Synthesize.model_validate(request(max_sag_mm=0.25)))["bundle"]
    assert not synthesize(Synthesize.model_validate(request(max_shank_shear_mpa=0.1)))["bundle"]
    with pytest.raises(ValidationError):
        Synthesize.model_validate(request(width_in=27.001))
    with pytest.raises(ValidationError):
        Synthesize.model_validate(request(step_url="file:///x"))


def test_reject_bad_asset_and_mislabeled_frame(tmp_path):
    fake = tmp_path / "fake.step"
    fake.write_bytes(b"changed")
    with pytest.raises(ValueError, match="STEP changed"):
        install(fake)
    task = Swerve(kind="swerve_base.v1")
    source = task.source(rank(task)[0][0])
    source.graph["features"]["cross_raw"]["size"][0] += 1
    with pytest.raises(ValueError, match="disagree"):
        prepare(source)


def test_issue_read_and_replay(tmp_path):
    async def run():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            cat = (await client.call_tool("equipment_catalog", {})).structuredContent["wcp_x2"]
            assert len(cat["tube_options"]) == 3 and "WCP-0261" in cat["included"]
            r = await client.call_tool("design_synthesize", {"request": request()})
            assert not r.isError, r.content
            bundle = r.structuredContent["bundle"]
            v = await client.call_tool(
                "artifact_read", {"request": {"handle": bundle["handle"], "name": "shop.pdf"}}
            )
            assert base64.b64decode(v.structuredContent["base64"]).startswith(b"%PDF-")
            return bundle

    result = asyncio.run(run())
    root = tmp_path / "v2" / result["run"]
    assert result["solids"] == 48 and result["swerve"]["vendor"] is None
    assert result["swerve"]["shop"]["max_axis_error_mm"] < 1e-6
    assert result["swerve"]["purchase"]["subtotal_usd"] == 3420.75
    with (root / "buy.csv").open() as f:
        assert {r["sku"]: int(r["quantity"]) for r in csv.DictReader(f)} == {
            "KIT-0093": 4,
            "KIT-0099": 4,
            "WCP-0940": 8,
            "WCP-1484": 4,
            "WCP-0922": 4,
            "WCP-1315": 1,
        }
    dims = json.loads((root / "inspection.json").read_text())["dimensions"]
    readings = {k: {"mm": v, "uncertainty_mm": 0} for k, v in dims.items()}

    def status():
        return inspect(
            Inspect(handle=result["handle"], readings=readings, basis="simulated", sample="A")
        )["status"]

    assert status() == "within_limits"
    readings["rr_max_stack_offset"]["mm"] = 0.2
    assert status() == "outside_limits"
    rebuilt = materialize(Materialize(project="drive", revision=result["revision"]))
    assert rebuilt["sha256"]["buy.csv"] == sha(root / "buy.csv") and "shop.pdf" in rebuilt["sha256"]
    source = Custom.model_validate(read(Read(project="drive"))["source"])
    changed = source.graph["features"]["head"] | {"height": 3.1}
    committed = commit(
        Write(
            project="drive",
            key="edit",
            base=result["revision"],
            operations=[{"op": "feature.replace", "id": "head", "value": changed}],
        )
    )
    assert "swerve" not in committed["source"]
    assert "swerve.design" in committed["changed"]


def test_http_rectangular_and_lighter(tmp_path):
    async def run():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer test"},
        ) as client:
            assert (await client.get("/v2/catalog")).json()["wcp_x2"]["core"][0][
                "sku"
            ] == "KIT-0093"
            r = await client.post(
                "/v2/synthesize", json=request(width_in=26.125, depth_in=28, max_sag_mm=0.9)
            )
            assert r.status_code == 200, r.text
            return r.json()["bundle"]

    bundle = asyncio.run(run())
    root = tmp_path / "v2" / bundle["run"]
    p = json.loads((root / "design.json").read_text())
    assert p["tube"] == "WCP-0921"
    assert blanks(p)["side"][0] == 660.4
    for name in ["cross", "side", "gusset"]:
        doc = ezdxf.readfile(root / (name + ".dxf"))
        assert len(doc.modelspace().query("CIRCLE")) == 10
    assert bundle["swerve"]["shop"]["lathe_operations"] == 0
    (root / "side.dxf").write_bytes(b"wrong")
    with pytest.raises(ConflictFile):
        artifact(Artifact(handle=bundle["handle"], name="side.dxf"))


def test_remote_read_block_boundary(tmp_path):
    path = tmp_path / "large.step"
    data = b"x" * (16 * BLOCK - 2) + b"abcdefgh"
    path.write_bytes(data)
    index = index_large_files(tmp_path)["block_index"][path.name]
    assert authenticated_block(path, index, 16 * BLOCK - 2, 8) == (
        b"abcdefgh",
        len(data),
        len(data),
    )
    assert authenticated_block(path, index, len(data), 9)[0] == b""
    with path.open("r+b") as f:
        f.seek(16 * BLOCK)
        f.write(b"!")
    with pytest.raises(ConflictFile):
        authenticated_block(path, index, 16 * BLOCK - 2, 8)


def test_frame_fixture():
    import hashlib

    with ZipFile("examples/swerve/results/wcp-x2-frame.zip") as z:
        manifest = json.loads(z.read("manifest.json"))
        for name, digest in manifest["sha256"].items():
            assert hashlib.sha256(z.read(name)).hexdigest() == digest
        assert "drivetrain.step" not in z.namelist()
        assert set(json.loads(z.read("sequence.json"))["module_tracks"]) == {"fr", "fl", "rl", "rr"}
        assert json.loads(z.read("drive.json"))["drive_motor_per_wheel"] == pytest.approx(
            6.39473684
        )

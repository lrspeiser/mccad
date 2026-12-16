"""Cross-domain acceptance tests through the same synthesis service."""

import asyncio
import base64
import csv
import io
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.http import app
from mccad.packages import Artifact, artifact, sha
from mccad.requirements import Check
from mccad.revisions import Missing, Read, read
from mccad.stock import SHEETS
from mccad.study import digest
from mccad.synthesis import Synthesize, rank, synthesize


def brief(name):
    return json.loads(Path(f"examples/synthesis/{name}.json").read_text())


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "local")


def check_bundle(tmp_path, result):
    assert result["outcome"] == "selected"
    package = result["bundle"]
    assert result["attempts"][-1]["id"] == result["selected"]
    assert package["status"] == "exploratory" and package["warnings"] == []
    root = tmp_path / "v2" / package["run"]
    assert digest(json.loads((root / "brief.json").read_text())) == result["brief_sha256"]
    for name, expected in package["sha256"].items():
        assert sha(root / name) == expected
    assert json.loads((root / "decision.json").read_text()) == {
        k: v for k, v in result.items() if k != "bundle"
    }
    assert sha(root / "assembly.step") == result["attempts"][-1]["assembly_step_sha256"]
    return root


@pytest.mark.fea
def test_beam_backtracks_with_real_step_solves(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("gmsh")
    req = Synthesize.model_validate(brief("support"))
    result = synthesize(req)
    root = check_bundle(tmp_path, result)
    assert result["screen"]["evaluated"] == 416
    first, second, last = result["attempts"]
    for a in (first, second):
        assert "fine_tip_mm" in a["failed"]
        assert all(c["passed"] for c in a["screen_checks"])
    assert last["failed"] == []
    case = json.loads((root / "case.json").read_text())
    assert case["step_sha256"] == sha(root / "part-carrier.step") == sha(root / "carrier.step")
    assert json.loads((root / "fea.json").read_text())["fine"]["tip_mm"] <= 0.075
    assert result["bundle"]["mass_g"] == pytest.approx(39.69)
    assert read(Read(project=req.project))["parent"] is None


def test_enclosure_nomatch_and_dry_run(tmp_path):
    result = synthesize(Synthesize.model_validate(brief("housing-tight")))
    assert result["outcome"] == "no_screen_match"
    assert result["screen"]["fewest_violations_example"]["failed"]
    assert result["attempts"] == [] and result["bundle"] is None
    preview = synthesize(Synthesize.model_validate(brief("housing") | {"screen_only": True}))
    assert preview["outcome"] == "screen_only"
    assert preview["screen"]["screen_passed"] == 4
    assert not list(tmp_path.iterdir())


def test_enclosure_electrical(tmp_path):
    if not shutil.which("ngspice"):
        pytest.skip("ngspice not installed")
    result = synthesize(Synthesize.model_validate(brief("housing")))
    root = check_bundle(tmp_path, result)
    assert result["bundle"]["solids"] == 14
    assert (root / "board.kicad_pcb").is_file()
    assert result["bundle"]["spice"]["surface_c"] <= 49
    assert 1.6 <= result["bundle"]["spice"]["sense_v"] <= 1.62


@pytest.mark.parametrize(
    "invalid", ["duplicated", "frame", "outside", "ambiguous", "bad_sku", "off_grid", "code"]
)
def test_bad_inputs(invalid):
    req = brief("lab")
    a, b, *_ = req["requirement"]["devices"]
    if invalid == "duplicated":
        b["id"] = a["id"]
    elif invalid == "frame":
        a["id"] = "frame"
    elif invalid == "outside":
        a["mounts"][0]["x_mm"] = a["width_mm"] + 1
    elif invalid == "ambiguous":
        a["sku"] = "4296"
    elif invalid == "bad_sku":
        req["requirement"]["devices"] = [{"id": "item", "sku": "fake", "supply": "buy"}]
    elif invalid == "off_grid":
        a["mounts"][0]["y_mm"] = 1.0001
    else:
        req["command"] = "ignored"
    with pytest.raises(ValidationError):
        Synthesize.model_validate(req)


def test_web_and_stock_limits():
    req = brief("lab")
    holes = req["requirement"]["devices"][0]["mounts"]
    holes[0] = holes[1].copy()
    result = synthesize(Synthesize.model_validate(req))
    assert result["outcome"] == "no_screen_match"
    assert result["screen"]["rejected_by"]["web_mm"] == result["screen"]["evaluated"]
    req = brief("robot")
    req["requirement"]["max_stock_usd_cents"] = 3200
    assert synthesize(Synthesize.model_validate(req))["outcome"] == "no_screen_match"
    assert SHEETS[0].nest(610, 610, 2)["per_sheet"] == 0
    assert SHEETS[-1].nest(500, 900, 2)["rotation_deg"] == 90
    assert SHEETS[-1].nest(500, 900, 2)["sheets"] == 2


def test_catalog_inventory_budget_and_canonical_order():
    data = brief("compute")
    data["requirement"]["max_purchase_usd_cents"] = 20000
    assert synthesize(Synthesize.model_validate(data))["outcome"] == "no_screen_match"
    data["requirement"]["devices"][0]["supply"] = "on_hand"
    a = rank(Synthesize.model_validate(data).requirement)[0][0]
    assert a.parameters["purchase_usd_cents"] == 15200
    data["requirement"]["devices"].reverse()
    b = rank(Synthesize.model_validate(data).requirement)[0][0]
    assert a.id == b.id


def test_budget_and_worker_failure_do_not_commit(monkeypatch, tmp_path):
    from mccad.support import Support

    req = Synthesize.model_validate(brief("support") | {"max_attempts": 1})
    monkeypatch.setattr(Support, "verify", lambda *args: [Check("test", 1, 0)])
    result = synthesize(req)
    assert result["outcome"] == "budget_exhausted" and result["selected"] is None
    assert result["attempts"][0]["failed"] == ["test"]
    data = brief("support")
    data["requirement"]["max_mass_g"] = 31
    assert synthesize(Synthesize.model_validate(data))["outcome"] == "all_trials_rejected"

    def unavailable(*args):
        raise RuntimeError("worker unavailable")

    monkeypatch.setattr(Support, "verify", unavailable)
    with pytest.raises(RuntimeError, match="worker unavailable"):
        synthesize(req)
    with pytest.raises(Missing):
        read(Read(project=req.project))
    checkpoints = [p for p in (tmp_path / "v2").iterdir() if p.is_dir()]
    assert checkpoints and result["attempts"][0]["checkpoint"]["run"] in {
        p.name for p in checkpoints
    }
    for folder in checkpoints:
        info = json.loads((folder / "manifest.json").read_text())
        assert info["status"] == "preview" and info["iteration_phase"] == "fit"
        assert info["rejected"] == ["test"] and not info["can_commit"]
        assert "assembly.glb" in info["sha256"] and "trial.json" in info["sha256"]
    with pytest.raises(ArithmeticError):
        Check("test", float("nan"), 0).evidence()


def test_robot_http(tmp_path):
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://local") as client:
            assert (await client.get("/v2/catalog")).status_code == 401
            client.headers["authorization"] = "Bearer local"
            assert len((await client.get("/v2/catalog")).json()["devices"]) == 3
            resp = await client.post("/v2/synthesize", json=brief("robot"))
            assert resp.status_code == 200, resp.text
            return resp.json()

    result = asyncio.run(run())
    root = check_bundle(tmp_path, result)
    layout = json.loads((root / "layout.json").read_text())
    assert (layout["width_mm"], layout["depth_mm"]) == (271.1, 230.7)
    assert all(p["rotation_deg"] == 90 for p in layout["placements"])
    assert layout["cut_plan"]["per_sheet"] == 4
    assert layout["purchase_usd_cents"] == 176400
    rows = list(csv.DictReader((root / "buy.csv").read_text().splitlines()))
    assert {r["sku"]: int(r["quantity"]) for r in rows} == {
        "am-0980": 2,
        "REV-11-1850": 5,
        "REV-11-1852": 5,
    }
    report = json.loads((root / "inspection.json").read_text())
    assert report["through_holes"] == 12 and report["max_error_mm"] < 1e-6
    assert report["dxf_sha256"] == sha(root / "plate.dxf")
    # Prove the geometry audit detects a discrepancy against the original interface.
    from mccad.plate_check import inspect

    changed = tmp_path / "changed"
    shutil.copytree(root, changed)
    brief_used = json.loads((changed / "equipment.json").read_text())
    brief_used["devices"][0]["mounts"][0]["x_mm"] += 1
    (changed / "equipment.json").write_text(json.dumps(brief_used))
    inspect(changed)
    assert json.loads((changed / "inspection.json").read_text())["max_error_mm"] == pytest.approx(1)


def test_custom_lab_plate_over_stdio(tmp_path):
    async def run():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            catalog = await client.call_tool("equipment_catalog", {})
            assert len(catalog.structuredContent["sheets"]) == 4
            message = await client.call_tool("design_synthesize", {"request": brief("lab")})
            assert not message.isError, message.content
            result = message.structuredContent
            handle = result["bundle"]["handle"]
            response = await client.call_tool(
                "artifact_read", {"request": {"handle": handle, "name": "buy.csv"}}
            )
            rows = list(
                csv.DictReader(
                    io.StringIO(base64.b64decode(response.structuredContent["base64"]).decode())
                )
            )
            assert len(rows) == 1 and rows[0]["sku"] == "am-5673"
            return result

    result = asyncio.run(run())
    root = check_bundle(tmp_path, result)
    assert result["bundle"]["mass_g"] == pytest.approx(234.6893516)
    assert read(Read(project="lab-fixture"))["revision"] == result["bundle"]["revision"]
    chunk = artifact(Artifact(handle=result["bundle"]["handle"], name="part-plate.step"))
    assert chunk["sha256"] == sha(root / "part-plate.step")


def test_parallel_selection_and_repeat(tmp_path):
    data = brief("compute") | {"parallel_trials": 2, "max_attempts": 2}
    req = Synthesize.model_validate(data)
    result = synthesize(req)
    assert len(result["attempts"]) == 2
    assert all(not a["failed"] for a in result["attempts"])
    assert result["selected"] == result["screen"]["shortlist"][0]["id"]
    again = synthesize(req)
    assert again["bundle"]["revision"] == result["bundle"]["revision"]
    assert again["bundle"]["run"] != result["bundle"]["run"]
    assert read(Read(project=req.project))["parent"] is None


def test_portable_results():
    from hashlib import sha256
    from zipfile import ZipFile

    base = Path("examples/synthesis/results")
    report = json.loads((base / "results.json").read_text())
    for name, summary in report.items():
        req = Synthesize.model_validate(brief(name))
        assert digest(req.model_dump()) == summary["brief_sha256"]
        if summary["outcome"] == "no_screen_match":
            assert json.loads((base / "no-match.json").read_text()) == synthesize(req)
            continue
        path = base / f"{name}.zip"
        assert sha(path) == summary["archive_sha256"]
        with ZipFile(path) as files:
            index = json.loads(files.read("manifest.json"))
            assert "handle" not in index
            assert set(files.namelist()) == {"manifest.json", *index["sha256"]}
            assert json.loads(files.read("brief.json")) == req.model_dump()
            assert json.loads(files.read("decision.json"))["selected"] == summary["candidate"]
            for member, expected in index["sha256"].items():
                assert sha256(files.read(member)).hexdigest() == expected
                if member in {"buy.csv", "layout.svg"}:
                    assert (base / f"{name}-{member}").read_bytes() == files.read(member)

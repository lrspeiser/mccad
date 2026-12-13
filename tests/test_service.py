"""Service cases must reject unstable interfaces, balance real loads and change the CAD."""

import asyncio
import csv
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.http import app
from mccad.packages import save
from mccad.revisions import Read, read
from mccad.service import Connection, Payload, Service, external_body
from mccad.synthesis import Synthesize, rank, synthesize

BASE = Path("examples/service")
OUT = BASE / "results"


def brief(name="robot"):
    return json.loads((BASE / (name + ".json")).read_text())


def require_fea():
    pytest.importorskip("gmsh")
    return pytest.importorskip("skfem")


def test_input_and_trial_order():
    req = Synthesize.model_validate(brief())
    choices, summary = rank(req.requirement)
    assert summary["evaluated"] == 60480
    trial = req.service.trial_order(choices)
    assert [(v.parameters["rail_bolts"], v.parameters["sheet_sku"]) for v in trial[:6]] == [
        (b, s) for s in ("am-0980", "am-5673") for b in (2, 3, 4)
    ]
    for broken in ("payload", "force", "restraint", "material", "diameter"):
        job = brief("lab")
        model = job["service"]
        if broken == "payload":
            model["payloads"] = {}
        elif broken == "force":
            model["loads"][1]["forces"][0]["device"] = "other"
        elif broken == "restraint":
            job["requirement"]["devices"][0]["mounts"].pop()
        elif broken == "material":
            del model["materials"]["6061_t6"]
        else:
            model["limits"] = {"stage": {"min_contact_diameter_mm": 5}}
        with pytest.raises(ValidationError):
            Synthesize.model_validate(job)
    with pytest.raises(ValidationError):
        Connection(min_friction=0.2)
    with pytest.raises(ValidationError):
        Connection(max_panel_bearing_mpa=100)
    with pytest.raises(ValidationError):
        Synthesize.model_validate(brief() | {"service": brief("lab")["service"]})
    pos = {"x_mm": 9, "y_mm": 15, "width_mm": 82, "depth_mm": 138, "rotation_deg": 90}
    p = Payload(mass_g=100, center_mm=[76, 35, 58])
    assert external_body(pos, p, 3)["center_mm"] == [56, 91, 61]


@pytest.mark.fea
def test_clamped_disk_reference():
    fem = require_fea()
    from mccad.service_fea import bending

    # Uniform load of 1 on a clamped unit-radius disk. Center displacement = qR^4/(64D).
    e, nu, t = 1e6, 0.3, 0.05
    target = 12 * (1 - nu**2) / (64 * e * t**3)
    errors = []
    for n in (3, 4, 5):
        mesh = fem.MeshTri.init_circle(nrefs=n)
        basis, k = bending(mesh, e, nu, t)
        force = fem.LinearForm(lambda u, w: u).assemble(basis)
        result = fem.solve(*fem.condense(k, force, D=basis.get_dofs()))
        origin = np.argmin(np.linalg.norm(mesh.p, axis=0))
        errors.append(abs(result[basis.nodal_dofs[0, origin]] / target - 1))
    assert errors[2] < 0.006 and errors[2] < errors[1] / 3 < errors[0] / 9


@pytest.mark.fea
def test_release_against_independent_refactorization(tmp_path):
    require_fea()
    from scipy.sparse import bmat
    from scipy.sparse.linalg import splu

    from mccad.plane import surface
    from mccad.service_fea import states, system

    with ZipFile(OUT / "robot.zip") as z:
        case = json.loads(z.read("service.json"))
        z.extract("part-plate.step", tmp_path)
    duty = Service.model_validate(case["duty"])
    mesh = surface(tmp_path / "part-plate.step", case, 9, 18)
    k, c, f, *_ = system(mesh, case, duty)
    N = k.shape[0]
    for removed, u, forces in states(k, c, f, [3, 7], 4000):
        mask = np.ones(c.shape[0], dtype=bool)
        if removed >= 0:
            mask[3 * removed : 3 * removed + 3] = False
            assert np.max(np.abs(forces[~mask])) < 1e-9
        a = c[mask] * 800
        result = splu(bmat([[k, a.T], [a, None]], format="csc")).solve(
            np.vstack([f, np.zeros((a.shape[0], f.shape[1]))])
        )
        np.testing.assert_allclose(u, result[:N], atol=1e-8)
        np.testing.assert_allclose(forces[mask], result[N:] * 800, atol=1e-7)


@pytest.mark.fea
def test_replay_catches_edits_and_supplies_all_fields(tmp_path):
    require_fea()
    from mccad.service_fea import simulate

    with ZipFile(OUT / "lab.zip") as z:
        data = json.loads(z.read("service.json"))
        for filename in data["sha256"]:
            z.extract(filename, tmp_path)
        old = json.loads(z.read("response.json"))
    data["duty"]["save_all_fields"] = True
    save(tmp_path, "service.json", data)
    fresh = simulate(tmp_path)
    assert len(fresh["fine"]["field_cases"]) == 18
    assert fresh["summary"]["governing"] == old["summary"]["governing"]
    assert fresh["fine"]["cases"][7]["bend_mm"] == pytest.approx(
        old["fine"]["cases"][7]["bend_mm"], rel=1e-5
    )
    assert "frame.slip_fraction" in fresh["summary"]["without_limit"]
    data["axes"][0]["xy"][0] += 0.1
    save(tmp_path, "service.json", data)
    with pytest.raises(ValueError, match="differ"):
        simulate(tmp_path)
    with (tmp_path / "part-plate.step").open("ab") as f:
        f.write(b"!")
    with pytest.raises(ValueError, match="changed service STEP"):
        simulate(tmp_path)


def test_archives_and_reactions():
    comparison = json.loads((OUT / "comparison.json").read_text())
    assert comparison["robot"]["parent"] == comparison["four"]["revision"]
    assert comparison["robot"]["trials"][0]["id"] == comparison["four"]["selected"]
    for name, row in comparison.items():
        p = OUT / (name + ".zip")
        assert hashlib.sha256(p.read_bytes()).hexdigest() == row["archive_sha256"]
        with ZipFile(p) as z:
            manifest = json.loads(z.read("manifest.json"))
            assert not manifest["service"]["hardware_qualified"] and not manifest["warnings"]
            assert set(z.namelist()) == {"manifest.json", *manifest["sha256"]}
            assert all(
                hashlib.sha256(z.read(k)).hexdigest() == v for k, v in manifest["sha256"].items()
            )
            case = json.loads(z.read("service.json"))
            result = json.loads(z.read("response.json"))
            assert all(
                hashlib.sha256(z.read(k)).hexdigest() == v for k, v in case["sha256"].items()
            )
            assert result["case_sha256"] == manifest["sha256"]["service.json"]
            for key in (
                "failure-modes.csv",
                "joint-loads.csv",
                "layout.svg",
                "buy.csv",
                "drill.csv",
            ):
                assert z.read(key) == (OUT / (name + "-" + key)).read_bytes()
            for mesh in ("coarse", "fine"):
                records = result[mesh]["cases"]
                assert len(records) == len(case["duty"]["loads"]) * (1 + len(case["axes"]))
                for r in records:
                    assert max(r["errors"].values()) < 2e-5
                    assert r["released"] not in r["reactions_n"]
                    if r["load"] in ("weight", "upright"):
                        frame = sum(
                            v[2] for k, v in r["reactions_n"].items() if k.startswith("frame_")
                        )
                        assert frame == pytest.approx(
                            case["supported_mass_g"] * 0.00980665, rel=1e-6
                        )
                    if r["load"] == "lateral":
                        frame = sum(
                            v[0] for k, v in r["reactions_n"].items() if k.startswith("frame_")
                        )
                        assert frame == pytest.approx(
                            -case["supported_mass_g"] * 0.00980665 * 6, rel=1e-6
                        )


@pytest.mark.fea
@pytest.mark.skipif(not shutil.which("ngspice"), reason="requires installed circuit solver")
def test_repair_through_http(tmp_path, monkeypatch):
    require_fea()
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")

    async def run():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"authorization": "Bearer test"},
        ) as api:
            response = await api.post("/v2/synthesize", json=brief())
            assert response.status_code == 200, response.text
            return response.json()

    result = asyncio.run(run())
    first, second, third = result["attempts"]
    assert first["failed"] == ["panel_bend_mm", "device_motion_mm"]
    assert first["service"]["governing"]["released"] == "frame_joint_3"
    assert not second["failed"] and not third["failed"] and second["id"] == result["selected"]
    bundle = result["bundle"]
    assert bundle["solids"] == 57 and bundle["installation"]["joints"] == 10
    assert bundle["service"]["cases_per_mesh"] == 33
    assert bundle["mass_g"] == pytest.approx(169.249, abs=0.001)
    root = tmp_path / "v2" / bundle["run"]
    assert (root / "rail.dxf").is_file()
    rows = list(csv.DictReader((root / "buy.csv").read_text().splitlines()))
    assert [int(r["pieces_needed"]) for r in rows[1:]] == [30, 60, 30]
    assert len(json.loads((root / "sequence.json").read_text())["tracks"]) == 57
    assert len(json.loads((root / "installation.json").read_text())["plate_to_frame"]) == 6
    assert bundle["spice"]["surface_c"] <= 48


@pytest.mark.fea
def test_mcp_lab_and_refusal_on_low_clamp(tmp_path, monkeypatch):
    require_fea()
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    async def run():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as stream, ClientSession(*stream) as agent:
            await agent.initialize()
            out = await agent.call_tool("design_synthesize", {"request": brief("lab")})
            assert not out.isError, out.content
            return out.structuredContent

    result = asyncio.run(run())
    assert result["attempts"][0]["failed"]
    assert result["bundle"]["service"]["stock"] == "am-5673"
    job = brief("lab")
    job["base"] = result["bundle"]["revision"]
    job["requirement"]["material"] = "6061_t6"
    job["service"]["limits"] = {"frame": {"min_clamp_n": 0.25, "min_friction": 0.1}}
    result = synthesize(Synthesize.model_validate(job))
    assert result["outcome"] == "all_trials_rejected" and not result["bundle"]
    assert "frame.slip_fraction" in result["attempts"][0]["failed"]
    assert read(Read(project=job["project"]))["revision"] == job["base"]


def test_three_surviving_points_and_simultaneous_slip():
    # With three non-collinear feet their vertical reactions follow directly from
    # force and the two overturning moments, independent of panel stiffness.
    with ZipFile(OUT / "robot.zip") as z:
        case = json.loads(z.read("service.json"))
        report = json.loads(z.read("response.json"))
    unit = case["bodies"]["unit_1"]
    x, y, z = unit["center_mm"]
    h = z - case["parameters"]["thickness_mm"] / 2
    weight = unit["mass_g"] * 0.00980665
    pos = {a["id"]: a["xy"] for a in case["axes"] if a["group"] == "unit_1"}
    solutions = 0
    peak = 0
    for mesh in ("coarse", "fine"):
        for row in report[mesh]["cases"]:
            for key, v in row["reactions_n"].items():
                if key in pos:
                    peak = max(peak, (max(0, -v[2]) + np.hypot(*v[:2]) / 0.2) / 35)
            if row["load"] != "lateral" or row["released"] not in pos:
                continue
            keys = [k for k in pos if k != row["released"]]
            matrix = np.array([[1, *pos[k]] for k in keys]).T
            expected = np.linalg.solve(matrix, weight * np.array([2, 2 * x + 6 * h, 2 * y]))
            observed = [row["reactions_n"][k][2] for k in keys]
            np.testing.assert_allclose(observed, expected, atol=1e-7)
            solutions += 1
    assert solutions == 8
    slip = next(c for c in report["summary"]["checks"] if c["metric"] == "unit_1.slip_fraction")
    assert slip["actual"] == pytest.approx(peak, rel=1e-8)


def test_clamp_isolated_control_and_new_pattern():
    comparison = json.loads((OUT / "comparison.json").read_text())
    default = comparison["robot"]
    lower = comparison["clamp"]
    assert [t["id"] for t in default["trials"]] == [t["id"] for t in lower["trials"]]
    assert lower["trials"][1]["failed"] == ["frame.slip_fraction"]
    assert lower["selected"] == default["trials"][2]["id"]
    assert (
        lower["solids"] == 65
        and lower["listed_batch_usd_cents"] == default["listed_batch_usd_cents"]
    )
    with ZipFile(OUT / "robot.zip") as original, ZipFile(OUT / "clamp.zip") as modified:
        old = json.loads(original.read("brief.json"))
        new = json.loads(modified.read("brief.json"))
        assert old["requirement"] == new["requirement"]
        assert old["service"]["limits"]["frame"]["min_clamp_n"] == 35
        old["service"]["limits"]["frame"]["min_clamp_n"] = 10
        assert old["service"] == new["service"]
        assert json.loads(modified.read("manifest.json"))["installation"]["joints"] == 12
        assert len(json.loads(modified.read("installation.json"))["plate_to_frame"]) == 8
        assert new["service"]["limits"]["unit_1"]["min_clamp_n"] == 35
    for a, b in zip(default["trials"], lower["trials"], strict=True):
        for k in ("frame.shear_n", "frame.lift_n", "panel_bend_mm", "device_motion_mm"):
            assert b["peaks"][k] == pytest.approx(a["peaks"][k], rel=1e-6)
        assert b["peaks"]["frame.slip_fraction"] == pytest.approx(
            a["peaks"]["frame.slip_fraction"] * 3.5, rel=1e-6
        )

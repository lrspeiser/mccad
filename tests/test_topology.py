"""Acceptance of a generated profile, independent load replay and rejection evidence."""

import asyncio
import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.revisions import compile_model
from mccad.synthesis import Synthesize, rank

BASE = Path("examples/topology")
RESULTS = BASE / "results"


def job(name="robot"):
    return Synthesize.model_validate_json((BASE / f"{name}.json").read_bytes())


def test_extruded_concave_profile():
    from mccad.solids import evaluate

    profile = [[0, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]]
    graph = {
        "unit": "mm",
        "version": "model.v1",
        "features": {"joint": {"op": "extrude", "profile": profile, "height": 3, "z": -1}},
        "parts": {"body": {"body": "joint", "density_kg_m3": 2700}},
        "occurrences": {"one": {"part": "body", "origin": [0, 0, 0]}},
    }
    plan = compile_model(graph)
    solid = evaluate(plan["model"]["features"], plan["order"])["joint"]
    assert solid.Volume() == pytest.approx(192)
    assert solid.Center().z == pytest.approx(0.5)
    for vertices in (
        profile + [profile[0]],
        [[0, 0], [10, 10], [0, 10], [10, 0]],
        [[0, 0], [1, 0], [2, 0]],
    ):
        graph["features"]["joint"]["profile"] = vertices
        with pytest.raises(ValueError, match="PROFILE"):
            compile_model(graph)


def test_sites_and_replay_archive():
    req = job().requirement.model_dump()
    with pytest.raises(ValidationError, match="separate"):
        Synthesize.model_validate(
            {"project": "bad", "requirement": req | {"anchors": [req["anchors"][0]] * 2}}
        )
    with pytest.raises(ValidationError, match="0.1 N"):
        Synthesize.model_validate(
            {"project": "bad", "requirement": req | {"loads": [req["loads"][0] | {"fy_n": 0}]}}
        )
    results = json.loads((RESULTS / "comparison.json").read_bytes())
    precision = results["precision"]
    assert precision["parent"] == results["robot"]["revision"]
    assert precision["attempts"][0]["trial"] == results["robot"]["trial"]
    assert precision["attempts"][0]["failed"] == ["load_0.motion_mm"]
    assert precision["trial"] != precision["attempts"][0]["trial"]
    assert precision["mass_g"] > results["robot"]["mass_g"]
    for key, result in results.items():
        path = RESULTS / f"{key}.zip"
        assert sha256(path.read_bytes()).hexdigest() == result["archive_sha256"]
        with ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            for member, expected in manifest["sha256"].items():
                assert sha256(z.read(member)).hexdigest() == expected
            assert z.read("assembly.step") == (RESULTS / f"{key}.step").read_bytes()
            assert z.read("web.dxf") == (RESULTS / f"{key}.dxf").read_bytes()
            case = json.loads(z.read("load.json"))
            assert case["step_sha256"] == sha256(z.read("part-web.step")).hexdigest()
            assert manifest["interference_count"] == 0
            assert manifest["solids"] == 1 + 2 * result["properties"]["fit"]["joints"]
            assert (
                min(result["properties"]["fit"]["clearances_mm"])
                >= case["requirement"]["clearance_mm"]
            )
            for check in result["properties"]["cases"]:
                assert check["motion_mm"] <= case["requirement"]["max_motion_mm"]
                assert check["peak_mpa"] <= case["requirement"]["max_stress_mpa"]
                assert check["force_imbalance"] < 1e-6 and check["moment_imbalance"] < 1e-6
                assert np.allclose(np.add(check["support_n"], check["load_n"]), 0, atol=1e-6)


@pytest.mark.fea
def test_quad_and_infeasible_search():
    pytest.importorskip("shapely")
    from mccad.density import quad

    k = quad()
    xy = np.array([[0, 0], [1, 0], [1, 1], [0, 1]])
    for mode in (np.ones(8), (xy[:, ::-1] * [-1, 1]).ravel()):
        assert np.allclose(k @ mode, 0, atol=1e-9)
    u = (xy * [1, -0.33]).ravel()
    assert u @ k @ u == pytest.approx(1)
    task = job().requirement
    impossible = task.model_copy(
        update={"keepouts": [task.keepouts[0].model_copy(update={"radius_mm": 98})]}
    )
    choices, summary = rank(impossible)
    assert not choices and summary["rejected_by"] == {"no_connected_profile": summary["evaluated"]}


@pytest.mark.fea
def test_raw_replay_and_tamper(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("gmsh")
    from mccad.plane import simulate

    with ZipFile(RESULTS / "lab.zip") as z:
        for name in ["part-web.step", "load.json"]:
            (tmp_path / name).write_bytes(z.read(name))
        baseline = json.loads(z.read("plane.json"))
    observed = simulate(tmp_path)
    for current, prev in zip(observed["fine"]["cases"], baseline["fine"]["cases"], strict=True):
        assert current["motion_mm"] == pytest.approx(prev["motion_mm"], rel=0.01)
    with (tmp_path / "part-web.step").open("ab") as f:
        f.write(b" ")
    with pytest.raises(ValueError, match="match STEP"):
        simulate(tmp_path)


@pytest.mark.fea
def test_agent_screen_and_parameter_changes(tmp_path, monkeypatch):
    pytest.importorskip("shapely")
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    async def call():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            response = await client.call_tool(
                "design_synthesize", {"request": job().model_dump() | {"screen_only": True}}
            )
            assert not response.isError, response.content
            return response.structuredContent

    result = asyncio.run(call())
    assert result["outcome"] == "screen_only" and not list(tmp_path.iterdir())
    base = result["screen"]["shortlist"][0]["parameters"]
    task = job().requirement
    moved = task.model_copy(update={"keepouts": [task.keepouts[0].model_copy(update={"y_mm": 32})]})
    choices, summary = rank(moved)
    assert summary["screen_passed"] > 0
    assert choices[0].parameters["profile_sha256"] != base["profile_sha256"]
    assert choices[0].parameters["obstacle_gap_mm"] >= moved.clearance_mm

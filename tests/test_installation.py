"""Exercise composition and the physical contracts of installed assemblies."""

import asyncio
import csv
import json
import math
import os
import shutil
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.assembly import install
from mccad.enclosure import estimates
from mccad.http import app
from mccad.instrument import Instrument
from mccad.packages import materialize, sha
from mccad.revisions import Materialize, Read, Write, commit, compile_model, read
from mccad.sequence import assemble, placement_hash, sample
from mccad.synthesis import Synthesize, rank, synthesize


def brief(name="robot"):
    return json.loads(Path(f"examples/installed/{name}.json").read_text())


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")


def chosen(name):
    job = Synthesize.model_validate(brief(name))
    return job.requirement.source(rank(job.requirement)[0][0])


def inspect_bundle(tmp_path, result, count):
    assert result["outcome"] == "selected" and len(result["attempts"]) == 1
    bundle = result["bundle"]
    assert bundle["solids"] == count * 30 + 1 and not bundle["warnings"]
    assert bundle["spice"]["surface_c"] <= 48
    assert bundle["spice"]["sense_v"] == pytest.approx(1.612115)
    root = tmp_path / "v2" / bundle["run"]
    for key, value in bundle["sha256"].items():
        assert sha(root / key) == value
    sequence = json.loads((root / "sequence.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    assert sequence["placements_sha256"] == placement_hash(plan)
    assert set(sequence["tracks"]) == set(plan["placements"])
    for track in sequence["tracks"].values():
        assert sample(track, 0) is None
        assert sample(track, track["start_s"])[0] == tuple(track["from_mm"])
        assert sample(track, sequence["duration_s"] - 1 / 24) == ((0, 0, 0), 0)
    report = json.loads((root / "installation.json").read_text())
    assert report["assembly_step_sha256"] == sha(root / "assembly.step")
    assert all(c["passed"] for c in report["checks"])
    assert len(report["inspection"]["joints"]) == 4 * count
    assert max(j["axis_error_mm"] for j in report["inspection"]["joints"]) < 1e-5
    assert len(report["inspection"]["units"]) == count
    assert all(u["pcb_vertical_drop"] for u in report["inspection"]["units"])
    assert (root / "assembly.svg").read_text().count("<path") > 100
    for i in range(1, count + 1):
        assert (root / f"group-unit_{i}.step").is_file()
        for j in range(4):
            assert (root / f"group-unit_{i}_joint_{j}.step").is_file()
    rows = list(csv.DictReader((root / "buy.csv").read_text().splitlines()))
    assert sum(int(r["subtotal_usd_cents"]) for r in rows) == report["listed_usd_cents"]
    assert len(list(csv.DictReader((root / "drill.csv").read_text().splitlines()))) == 4 + count * 4
    assert len(list(csv.DictReader((root / "bom.csv").read_text().splitlines()))) == count * 30 + 1
    assert len(json.loads((root / "open-items.json").read_text())["batch"]) == 4
    return root, report, rows


@pytest.mark.skipif(not shutil.which("ngspice"), reason="requires installed electrical solver")
def test_robot_http_and_geometry_faults(tmp_path):
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://local") as http:
            r = await http.post(
                "/v2/synthesize", json=brief(), headers={"authorization": "Bearer test"}
            )
            assert r.status_code == 200, r.text
            return r.json()

    result = asyncio.run(run())
    root, report, rows = inspect_bundle(tmp_path, result, 1)
    assert result["screen"]["screen_passed"] == 288
    assert report["listed_usd_cents"] == 4007
    assert rows[1]["sku"] == "2800-0004-0012"
    assert rows[2]["pieces_needed"] == "24"
    assert report["inspection"]["units"][0]["port_face_center_mm"][0] == pytest.approx(72)
    from mccad.installed_check import inspect
    from mccad.solids import evaluate, location

    spec = Instrument.model_validate_json((root / "source.json").read_text())
    props = json.loads((root / "properties.json").read_text())
    plan = json.loads((root / "plan.json").read_text())
    graph = plan["model"]
    bodies = evaluate(graph["features"], plan["order"])
    shapes = {
        key: bodies[graph["parts"][v["part"]]["body"]].moved(location(plan["placements"][key]))
        for key, v in graph["occurrences"].items()
    }
    k = "unit_1_joint_0_nut"
    with pytest.raises(ValueError, match="unseated"):
        inspect(spec, shapes | {k: shapes[k].translate((0, 0, -0.2))}, plan, props)
    k = "unit_1_joint_0_bolt"
    with pytest.raises(ValueError, match="axes"):
        inspect(spec, shapes | {k: shapes[k].translate((0.12, 0, 0))}, plan, props)
    import cadquery as cq

    obstacle = cq.Solid.makeBox(4, 4, 4, (70, 2, 12))
    assert (
        inspect(spec, shapes | {"obstacle": obstacle}, plan, props)["obstructions"][0]["obstacle"]
        == "obstacle"
    )


@pytest.mark.skipif(not shutil.which("ngspice"), reason="requires installed electrical solver")
def test_lab_mcp(tmp_path):
    async def run():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            msg = await client.call_tool("design_synthesize", {"request": brief("lab")})
            assert not msg.isError, msg.content
            return msg.structuredContent

    result = asyncio.run(run())
    root, report, rows = inspect_bundle(tmp_path, result, 2)
    assert result["screen"]["screen_passed"] == 84
    assert report["listed_usd_cents"] == 34953
    assert rows[1]["sku"] == "2800-0004-0016"
    assert [int(r["quantity"]) for r in rows] == [1, 2, 3, 2]
    assert report["world_frames"]["unit_2"]["rotation"] == [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
    assert [v["port_face_center_mm"][1] for v in report["inspection"]["units"]] == pytest.approx(
        [83, 239]
    )
    assert json.loads((root / "screen.json").read_text())["mass_g"] == pytest.approx(
        result["bundle"]["mass_g"]
    )


def test_revise_replay_and_thermal_coupling(tmp_path):
    spec = chosen("robot")
    assert estimates(spec.housing)["surface_c"] < spec.metrics()["surface_c"]
    a = commit(Write(project="installed", key="a", source=spec))
    b = commit(
        Write(
            project="installed",
            key="b",
            base=a["revision"],
            operations=[
                {"op": "parameter.set", "id": "depth_mm", "value": {"unit": "mm", "value": 56}}
            ],
        )
    )
    assert {
        "part.case_base",
        "part.plate",
        "frame.unit_1",
        "analysis.thermal",
        "installation.interfaces",
    } <= set(b["changed"])
    assert not {"part.m4_nut", "part.case_pcb", "electronics.dc", "procurement"} & set(b["changed"])
    assert (
        read(Read(project="installed", revision=a["revision"]))["source"]["housing"]["depth_mm"]
        == 54
    )
    built = materialize(Materialize(project="installed", revision=b["revision"]))
    root = tmp_path / "v2" / built["run"]
    assert not built["warnings"] and built["installation"]["joints"] == 4
    assert (root / "plate.dxf").is_file() and (root / "board.kicad_pcb").is_file()
    assert json.loads((root / "layout.json").read_text()) != spec.layout().candidate.parameters
    with pytest.raises(ValueError, match="site-controlled"):
        commit(
            Write(
                project="installed",
                key="c",
                base=b["revision"],
                operations=[
                    {"op": "parameter.set", "id": "port_x_mm", "value": {"unit": "mm", "value": 20}}
                ],
            )
        )


@pytest.mark.parametrize(
    "key,value,reason",
    [
        ("max_below_mm", 4, "max_underside_mm"),
        ("max_above_mm", 12, "above_mm"),
        ("frame_pitch_x_mm", 100, "lane_required_mm"),
        ("frame_pitch_y_mm", 50, "cross_lane_required_mm"),
        ("max_listed_usd_cents", 1000, "listed_usd_cents"),
        ("thermal_reserve_c", 21, "planning_surface_c"),
    ],
)
def test_unsatisfied_environment(tmp_path, key, value, reason):
    req = brief()
    task = req["requirement"]
    (task["site"] if key in task["site"] else task)[key] = value
    result = synthesize(Synthesize.model_validate(req))
    assert result["outcome"] == "no_screen_match"
    assert result["screen"]["rejected_by"][reason] > 0
    assert not list(tmp_path.iterdir())


def test_direct_installs_are_validated():
    data = chosen("robot").model_dump()
    with pytest.raises(ValidationError, match="bolt"):
        Instrument.model_validate(data | {"bolt_mm": 10})
    with pytest.raises(ValidationError, match="offset"):
        Instrument.model_validate(data | {"site": data["site"] | {"cable_offset_mm": 3}})


@pytest.mark.parametrize("edge", ["front", "right", "rear", "left"])
def test_all_cardinal_plate_mates(edge):
    spec = chosen("robot")
    site = spec.site.model_dump() | {"exit_side": edge, "frame_pitch_y_mm": 148}
    data = spec.model_dump() | {
        "site": site,
        "housing": spec.housing.model_dump()
        | {"port_x_mm": 22 if edge in ("front", "right") else 38},
    }
    spec = Instrument.model_validate(data)
    plan = compile_model(spec.graph())
    holes = spec.layout().candidate.parameters["holes"][4:]
    for i, h in enumerate(holes):
        pose = plan["frame_poses"][f"unit_1_joint_{i}"]
        assert pose["origin"] == pytest.approx([h["x_mm"], h["y_mm"], spec.sheet.thickness_mm])
    assert plan["placements"]["unit_1_j1"]["origin"][
        0 if spec.site.horizontal else 1
    ] == pytest.approx(72)


def test_generic_nested_frames_and_rotation(tmp_path):
    graph = {"unit": "mm", "version": "model.v1", "features": {}, "occurrences": {}, "parts": {}}
    part = {
        "unit": "mm",
        "version": "model.v1",
        "features": {
            "hex": {
                "op": "regular_prism",
                "sides": 6,
                "origin": [0, 0, 0],
                "height": 5,
                "across_flats": 7,
            }
        },
        "occurrences": {"one": {"part": "hex", "origin": [2, 0, 0], "frame": "mount"}},
        "parts": {"hex": {"body": "hex", "density_kg_m3": 1000}},
        "frames": {"mount": {"origin": [0, 3, 0]}},
    }
    z = math.sqrt(0.5)
    install(
        graph,
        part,
        "lib_",
        {
            "a": {"origin": [0, 0, 0], "rotation": [[z, -z, 0], [z, z, 0], [0, 0, 1]]},
            "b": {"origin": [10, 30, 0], "rotation": [[1, 0, 0], [0, 0, -1], [0, 1, 0]]},
        },
    )
    rev = commit(Write(project="angles", key="new", source={"kind": "custom.v1", "graph": graph}))
    bundle = materialize(Materialize(project="angles", revision=rev["revision"]))
    assert bundle["solids"] == 2 and bundle["interference_count"] == 0
    props = json.loads((tmp_path / "v2" / bundle["run"] / "properties.json").read_text())
    assert props["occurrences"]["a_one"]["center_mm"] == pytest.approx([-z, 5 * z, 2.5])
    assert props["occurrences"]["b_one"]["center_mm"] == pytest.approx([12, 27.5, 3])


def test_portable_assemblies():
    import hashlib
    from zipfile import ZipFile

    base = Path("examples/installed/results")
    comparison = json.loads((base / "comparison.json").read_text())
    for name, pair in comparison.items():
        selected = pair["reserved"]
        assert pair["nominal"]["surface_c"] > 49.9 and selected["surface_c"] < 48
        assert pair["underside_2mm"]["max_underside_mm"] == selected["evaluated"]
        assert "part.plate" in selected["changed"]
        assert "procurement" not in selected["changed"]
        assert pair["nominal"]["plate_xy_mm"][:4] == selected["plate_xy_mm"][:4]
        assert pair["nominal"]["plate_xy_mm"][4:] != selected["plate_xy_mm"][4:]
        path = base / f"{name}.zip"
        assert sha(path) == selected["archive_sha256"]
        with ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            assert manifest["revision"] == selected["revision"]
            assert manifest["warnings"] == [] and "handle" not in manifest
            assert set(z.namelist()) == {"manifest.json", *manifest["sha256"]}
            expected = brief(name) | {"base": pair["nominal"]["revision"]}
            assert (
                json.loads(z.read("brief.json")) == Synthesize.model_validate(expected).model_dump()
            )
            for key, expected_hash in manifest["sha256"].items():
                assert hashlib.sha256(z.read(key)).hexdigest() == expected_hash
                if key in ("assembly.svg", "buy.csv", "make.csv", "drill.csv"):
                    assert z.read(key) == (base / f"{name}-{key}").read_bytes()


def test_reject_invalid_timeline():
    plan = {
        "model": {"occurrences": {"case": {}, "pin": {}}},
        "placements": {"case": {}, "pin": {}},
    }
    stage = ("Case", 0.5, 1, [([["case"]], (0, 0, 100), 0, 0)])
    with pytest.raises(ValueError, match="cover"):
        assemble(plan, [stage], 3)
    with pytest.raises(ValueError, match="duplicate"):
        assemble(plan, [stage, ("Again", 1, 2, stage[3])], 3)
    with pytest.raises(ValueError, match="chronological"):
        assemble(plan, [stage, stage], 3)

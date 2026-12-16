"""Exercise public engineering contracts, with CAD and independent readbacks."""

import asyncio
import base64
import hashlib
import json
import math

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.engineering_profile import run as tray_run
from examples.engineering_profile import tray
from examples.engineering_route import run as board_run
from examples.engineering_route import unrouted
from examples.engineering_search import pattern
from examples.engineering_travel import BASE, sweep
from examples.project_transfer import workspace
from mccad.eda import cli_path
from mccad.http import app
from mccad.imported_pocket import Pocket, cut_pocket
from mccad.linkage_travel import FourBarTravel, distances, four_bar_travel, pose
from mccad.native_grid import NativeGrid
from mccad.pcb_route import RouteBoard, segment_gap, solve
from mccad.profiles import ProfileCompose, profile_compose
from mccad.sketch_driver import SketchDriver, solve_driver


def test_motion_interior_and_direction():
    r = FourBarTravel.model_validate(sweep(18))
    for a in r.input_deg:
        assert min(distances(r, pose(r, a)["pivots_mm"], 1))[0] > 0.5
    result = four_bar_travel(r)
    assert result["status"] == "blocked"
    lo, hi = result["first_violation_bracket_deg"]
    assert lo <= math.degrees(math.acos(10.5 / 18)) <= hi
    assert result["closest_sample"]["pair"] == ["crank", "post_1"]
    reverse = four_bar_travel(FourBarTravel.model_validate(sweep(18) | {"input_deg": [150, 15]}))
    assert reverse["status"] == "blocked"
    lo, hi = reverse["first_violation_bracket_deg"]
    assert lo >= 180 - math.degrees(math.acos(10.5 / 18)) >= hi
    clear = four_bar_travel(FourBarTravel.model_validate(sweep(58)))
    assert clear["certified_lower_bound_mm"] >= 0.5
    assert len(clear["source"]["graph"]["occurrences"]) == 9
    singular = four_bar_travel(
        FourBarTravel.model_validate(
            BASE | {"coupler_mm": 70, "rocker_mm": 70, "input_deg": [15, 290]}
        )
    )
    assert singular["status"] == "singular" and singular["closure_event"]["input_deg"] == 180
    assert singular["source"] is None
    near = sweep(-10.5)
    near["posts"][0]["center_mm"][0] = 50
    uncertain = four_bar_travel(FourBarTravel.model_validate(near))
    assert uncertain["status"] == "unresolved" and uncertain["certified_lower_bound_mm"] is None
    with pytest.raises(ValueError, match="radial"):
        FourBarTravel.model_validate(BASE | {"pin_diameter_mm": 4})


def test_sketch_conflict_construction_and_branch():
    points = list("abc")
    seed = {"a": [0, 0], "b": [5, 0], "c": [5, 5], "origin": [3, 3]}
    constraints = {
        name + axis: {"kind": axis, "point": name, "value": v}
        for name, p in seed.items()
        for axis, v in zip("xy", p, strict=True)
    }
    spec = {
        "seed_mm": seed,
        "construction": ["origin"],
        "constraints": constraints,
        "branches": {"abc": {"first": "a", "second": "b", "third": "c", "orientation": "ccw"}},
    }

    def evaluate():
        return solve_driver(points, SketchDriver.model_validate(spec))

    for x in [4, 2, 1]:
        constraints["bx"]["value"] = x
        assert evaluate()["status"] == "solved"
    constraints["bx"]["value"] = -1
    assert evaluate()["status"] == "branch_violation"
    constraints["wrong"] = {"kind": "x", "point": "a", "value": 4}
    assert evaluate()["irreducible_local_conflict"] == ["ax", "wrong"]


@pytest.mark.parametrize("face", ["+x", "-x", "+y", "-y", "+z", "-z"])
def test_local_pocket_edit(face):
    op = Pocket(
        op="pocket",
        target="piece",
        face=face,
        center_mm=[0, 0],
        size_mm=[24, 14],
        depth_mm=5,
        radius_mm=3,
    )
    body = cq.Workplane("XY").box(60, 60, 60).val()
    part = cut_pocket(body, op)
    revised = cut_pocket(
        part, op.model_copy(update={"previous": op, "center_mm": [6, 1], "radius_mm": 2})
    )
    assert revised.Volume() == pytest.approx(body.Volume() - 5 * (24 * 14 - (4 - math.pi) * 4))
    with pytest.raises(ValueError, match="Insufficient"):
        cut_pocket(body, op.model_copy(update={"depth_mm": 59.5}))
    with pytest.raises(ValueError, match="complete"):
        cut_pocket(part, op.model_copy(update={"previous": op.model_copy(update={"depth_mm": 4})}))


def test_colored_rotated_step_occurrence_mcp(tmp_path):
    cad = cq.Assembly()
    part = cq.Workplane("XY").box(90, 50, 12)
    cad.add(
        part, name="left", color=cq.Color(0.1, 0.3, 0.9), loc=cq.Location((0, 0, 0), (1, 1, 0), 37)
    )
    cad.add(part, name="right", loc=cq.Location((0, 0, 120)))
    path = tmp_path / "parts.step"
    cad.export(str(path))
    data = path.read_bytes()

    async def run():
        async with workspace(tmp_path, None) as call:
            ref = {"sha256": hashlib.sha256(data).hexdigest(), "format": "step", "size": len(data)}
            await call("artifact_register", ref | {"data_base64": base64.b64encode(data).decode()})
            doc = await call("cad_import", ref)
            row = next(r for r in doc["items"] if r["names"][-1] == "left")
            pocket = {"center_mm": [-15, 0], "size_mm": [18, 22], "depth_mm": 7, "radius_mm": 2}
            op = {"op": "pocket", "target": row["id"], **pocket}
            first = await call(
                "assembly_edit", {"source": doc["source"], "preview": False, "operations": [op]}
            )
            second = await call(
                "assembly_edit",
                {
                    "base": first["handle"],
                    "preview": False,
                    "operations": [op | {"previous": pocket, "center_mm": [15, 0], "radius_mm": 4}],
                },
            )
            assert second["summary"]["operations"][0]["affected"] == 1
            folder = tmp_path / "v2" / second["handle"].split(".")[0]
            solids = cq.importers.importStep(str(folder / "assembly.step")).solids().vals()
            assert sorted(s.Volume() for s in solids) == pytest.approx(
                [54000 - (18 * 22 - (4 - math.pi) * 16) * 7, 54000]
            )
            return folder

    asyncio.run(run())


def test_profile_rules_and_linked_grid():
    profile = profile_compose(ProfileCompose.model_validate(tray()))
    spec = {
        "kind": "native_grid.v1",
        "templates": {"tray": profile["source"]},
        "max_mass_g": 160,
        "axes": pattern(),
        "preferred_wall_mm": 3,
    }
    grid = NativeGrid.model_validate(spec)
    assert len(list(grid.candidates())) == 150
    features = grid.source(next(grid.candidates())).graph["features"]
    assert features["c"]["origin"] == [86, 11, -1]
    assert features["d"]["origin"] == [86, 53, -1]
    with pytest.raises(ValueError, match="unique"):
        NativeGrid.model_validate(spec | {"axes": pattern() + [pattern()[1]]})


def test_recheck_profile_and_api(tmp_path, monkeypatch):
    revision = asyncio.run(tray_run(tmp_path))
    rejected = json.loads((tmp_path / "rejected.json").read_text())
    assert rejected["rejected"] == ["PROFILE_WALL"]
    assert rejected["profile_walls"]["plate"]["limiting"]["mm"] == pytest.approx(1.246521)
    assert (tmp_path / "rejected.step").exists()
    drawings = json.loads((tmp_path / "drawing-report.json").read_text())
    assert drawings["source"]["revision"] == revision
    assert [row["center_mm"][0] for row in drawings["sheets"][0]["openings"]] == [9, 9, 88, 88]
    assert json.loads((tmp_path / "bom.json").read_text())["source"]["revision"] == revision
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.setenv("MCCAD_TOKEN", "test")

    async def http():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer test"},
        ) as client:
            response = await client.post("/v2/sketch/profile", json=tray())
            assert response.json()["status"] == "compiled"
            response = await client.post("/v2/assembly/four-bar/travel", json=sweep(18))
            assert response.json()["status"] == "blocked"
            resp = await client.post(
                "/v2/revisions/recheck",
                json={
                    "project": "sensor-tray",
                    "revision": revision,
                    "sheets": [{"target": "part", "part": "gone"}],
                    "pairs": [{"first": "plate", "second": "lost"}],
                },
            )
            assert resp.status_code == 200, resp.text
            review = resp.json()["recheck"]
            assert review["missing_occurrences"] == ["lost"] and review["missing_parts"] == ["gone"]
            assert "cost" in review["impact"]["invalidate_prior_evidence"]
            assert not review["release_authorized"]

    asyncio.run(http())


def test_routing_guards():
    assert segment_gap([0, 0], [3, 3], [0, 3], [3, 0]) == 0
    r = RouteBoard(
        handle="a" * 32 + "." + "b" * 64,
        nets=["SENSOR", "GND"],
        match=[{"first": "SENSOR", "second": "GND", "max_skew_mm": 1}],
    )
    text, board, result = solve(unrouted(), r)
    assert not result["length_checks"][0]["passed"] and board["segments"]
    with pytest.raises(ValueError, match="already contains"):
        solve(text, r)
    with pytest.raises(ValueError, match="rectangular"):
        solve(unrouted().replace("(setup", "(zone) (setup"), r)
    with pytest.raises(ValueError, match="pitch"):
        solve(unrouted(), r.model_copy(update={"pitch_mm": 0.7}))


@pytest.mark.skipif(not cli_path(), reason="KiCad CLI integration")
def test_kicad_roundtrip(tmp_path):
    asyncio.run(board_run(tmp_path))
    report = json.loads((tmp_path / "review/eda-export.json").read_text())
    assert report["kicad"]["checks"]["board"]["status"] == "clean"
    assert not report["issues"] and report["readback"]["status"] == "checked_subset"
    assert report["readback"]["straight_segments"]["F.Cu"]["required"] >= 4
    assert report["readback"]["drills_match"]
    job = json.loads((tmp_path / "review/fab-board-job.gbrjob").read_text())
    assert all((tmp_path / "review" / f["Path"]).is_file() for f in job["FilesAttributes"])


def test_contract_does_not_alias_same_named_components():
    from mccad.contract import definition

    doc = definition()
    schemas = doc["components"]["schemas"]
    assert set(schemas["Constraint"]["properties"]) == {"dimension", "value"}
    assert "Model__Constraint" in schemas
    assert set(schemas["mccad__team__Anchor"]["properties"]) == {"kind", "id"}
    assert "point" in schemas["mccad__sketch__Anchor"]["properties"]
    assert "value" in schemas["mccad__revisions__Replace"]["properties"]
    assert "target" in schemas["mccad__assembly_edit__Replace"]["properties"]

    def verify(obj):
        if isinstance(obj, list):
            for part in obj:
                verify(part)
        if isinstance(obj, dict):
            if "$ref" in obj:
                assert obj["$ref"].split("/")[-1] in schemas
            for part in obj.values():
                verify(part)

    verify(doc)

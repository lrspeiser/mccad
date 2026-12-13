import asyncio
import json
import math

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.constraint_path import path_request, run
from examples.first_part import mm
from mccad.http import app
from mccad.revisions import Read, compile_model, read
from mccad.sketch import SketchSolve, solve
from mccad.solids import evaluate
from tests.test_desktop_chat import run_chat


def test_path_solve_http_and_reject_degenerate_arc(monkeypatch):
    monkeypatch.setenv("MCCAD_TOKEN", "sketch-test")
    request = path_request()
    relationships = request["path"]["constraints"]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://localhost",
            headers={"authorization": "Bearer sketch-test"},
        ) as http:
            url = "/v2/sketch/solve"
            solved = (await http.post(url, json=request)).raise_for_status().json()
            assert solved["points"]["midline"] == [0, 15]
            assert solved["degrees_of_freedom"] == 0 and solved["units"] == "mm"
            relationships["pin_b"] = {"kind": "x", "point": "b", "value": 61}
            bad = (await http.post(url, json=request)).raise_for_status().json()
            assert bad["status"] == "inconsistent" and "feature" not in bad
            assert set(bad["conflicts"][0]["constraints"]) == {"origin_x", "reach", "pin_b"}
            del relationships["pin_b"]
            del relationships["origin_x"]
            free = (await http.post(url, json=request)).raise_for_status().json()
            assert free["status"] == "underconstrained" and free["degrees_of_freedom"] == 1
            assert free["free_dimensions"] == [{"point": "a", "axis": "x"}]
            relationships["origin_x"] = {"kind": "x", "point": "a", "value": 0}
            relationships["arc_projection"]["value"] = 0
            error = await http.post(url, json=request)
            assert error.status_code == 422 and "SKETCH_COLLINEAR_ARC" in error.text

    asyncio.run(exercise())


def test_invalid_crossing_path_stops_in_exact_kernel():
    path = {
        "points": ["a", "b", "c", "d"],
        "segments": [
            {"kind": "line", "start": start, "end": end}
            for start, end in [("a", "b"), ("b", "c"), ("c", "d"), ("d", "a")]
        ],
        "constraints": {
            f"{point}_{axis}": {"kind": axis, "point": point, "value": coordinate}
            for point, pair in {"a": (0, 0), "b": (10, 10), "c": (0, 10), "d": (10, 0)}.items()
            for axis, coordinate in zip("xy", pair, strict=True)
        },
    }
    result = solve(SketchSolve(profile="path", path=path, z=mm(0), height=mm(4)))
    graph = {
        "version": "model.v1",
        "unit": "mm",
        "features": {"crossing": result["feature"]},
        "parts": {"fixture": {"body": "crossing", "density_kg_m3": 2700}},
        "occurrences": {"one": {"part": "fixture", "origin": [0, 0, 0]}},
    }
    plan = compile_model(graph)
    with pytest.raises(ValueError, match="SKETCH_FACE"):
        evaluate(plan["model"]["features"], plan["order"], plan["sketch_points"])


def test_path_through_mcp_step_and_dimension_inspector(tmp_path, monkeypatch):
    trace = asyncio.run(run(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    assert trace["free"]["degrees_of_freedom"] == 1
    assert trace["contradiction"]["status"] == "inconsistent"
    assert not trace["clash"]["can_commit"]
    assert trace["clash"]["issues"][0]["occurrences"] == ["guide", "stop"]
    assert trace["clash"]["issues"][0]["volume_mm3"] > 0
    assert trace["shifted"]["can_commit"] and trace["shorter"]["can_commit"]
    exported = trace["exported"]
    selected = tmp_path / "v2" / exported["run"]
    guide = cq.importers.importStep(str(selected / "part-guide.step")).solids().val()
    assert guide.Volume() == pytest.approx(8 * (74 * 30 + math.pi * 15**2 / 2 - math.pi * 3**2))
    assert guide.BoundingBox().xmax == pytest.approx(89)
    assert any(face.geomType() == "CYLINDER" for face in guide.Faces())
    base = read(Read(project="arc-guide"))
    assert base["revision"] == exported["revision"]
    outline = base["source"]["graph"]["features"]["outline"]
    assert outline["path"]["constraints"]["reach"]["value"] == 74

    # The Mac inspector dispatches this request, then uses the same Apply action as chat.
    turn = "1" * 32
    events = run_chat(
        {
            "action": "dimension",
            "turn": turn,
            "context": {"project": "arc-guide", "base": base["revision"], "selection": "outline"},
            "edit": {
                "op": "sketch.dimension",
                "id": "outline",
                "dimension": "reach",
                "value": mm(72),
            },
        }
    )
    option = next(event["option"] for event in events if event["event"] == "option")
    assert option["ready"]
    assert read(Read(project="arc-guide"))["revision"] == base["revision"]
    operation = run_chat({"action": "apply", "turn": turn, "option": option["id"]})
    published = next(event["run"] for event in operation if event["event"] == "published")
    assert json.loads((tmp_path / "desktop" / "present.json").read_text())["run"] == published
    assert read(Read(project="arc-guide"))["revision"] == option["revision"]
    edited = tmp_path / "v2" / published / "part-guide.step"
    assert cq.importers.importStep(str(edited)).solids().val().BoundingBox().xmax == pytest.approx(
        87
    )

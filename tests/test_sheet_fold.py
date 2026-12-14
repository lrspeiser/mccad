import asyncio
import json
import math

import pytest

from examples.project_setup import verified_file
from examples.sheet_fold_demo import PROJECT, fixture, replay
from mccad.revisions import compile_model
from mccad.solids import evaluate


def test_parallel_fold_rebuilds_and_recovers_checked_exports(tmp_path):
    trace = asyncio.run(replay(tmp_path))
    assert trace["failed"]["interference_count"] == 1
    assert trace["fixed"]["interference_count"] == 0
    assert trace["clearance"]["distance_mm"] == pytest.approx(3)
    flat = trace["flat"]
    assert flat["flat_length_mm"] - trace["first_flat"]["flat_length_mm"] == pytest.approx(10)
    assert len(flat["bends"]) == 4
    assert len(flat["holes"]) == 6
    assert flat["holes"][2]["flange"] == 2
    assert flat["holes"][2]["x_mm"] == pytest.approx(trace["first_flat"]["holes"][2]["x_mm"])
    assert flat["holes"][3]["x_mm"] - trace["first_flat"]["holes"][3]["x_mm"] == pytest.approx(5)
    artifact = trace["exported"]
    for key in ("flat_step", "flat_file", "bend_schedule"):
        assert verified_file(tmp_path, artifact, flat[key]).is_file()
    assert trace["drawing"]["drawings"]["span_checks_passed"]
    assert verified_file(tmp_path, trace["drawing"], "drawing.pdf").read_bytes().startswith(b"%PDF")
    assert trace["offline_restore"]["revision"] == artifact["revision"]
    source = json.loads(verified_file(tmp_path, artifact, "source.json").read_text())
    assert trace["project"]["project"] == PROJECT
    assert source["graph"]["features"]["guard"]["flanges"][3]["length"] == 19


@pytest.mark.parametrize(
    ("target", "diagnostic"),
    [
        ("count", "SHEET_SEQUENCE"),
        ("angle", "SHEET_BEND_ANGLE"),
        ("flange", "SHEET_HOLE_FLANGE"),
        ("edge", "SHEET_HOLE_EDGE"),
        ("overlap", "SHEET_HOLE_OVERLAP"),
        ("k", "SHEET_K_FACTOR"),
    ],
)
def test_fold_diagnoses_invalid_process_inputs(target, diagnostic):
    graph = fixture()["graph"]
    guard = graph["features"]["guard"]
    match target:
        case "count":
            guard["flanges"].pop()
        case "angle":
            guard["bends"][0]["angle_deg"] = 0
        case "flange":
            guard["holes"][0]["flange"] = 8
        case "edge":
            guard["holes"][0]["offset"] = guard["holes"][0]["radius"]
        case "overlap":
            guard["holes"][1] = dict(guard["holes"][0])
        case "k":
            guard["bends"][2]["k_factor"] = 0.51
    with pytest.raises(ValueError, match=diagnostic):
        compile_model(graph)


def test_exact_fold_rejects_self_intersection():
    graph = fixture()["graph"]
    guard = graph["features"]["guard"]
    guard["flanges"] = [{"length": value} for value in (20, 10, 10, 10, 40)]
    guard["bends"] = [{"inside_radius": 3, "angle_deg": 90, "k_factor": 0.42}] * 4
    guard["holes"] = []
    plan = compile_model(graph)
    with pytest.raises(ValueError, match="SHEET_FOLD_(VALIDITY|GEOMETRY)"):
        evaluate(plan["model"]["features"], plan["order"])


def test_unequal_signed_bends_normalize_and_preserve_volume():
    original = {
        "op": "sheet_fold",
        "width": 24,
        "thickness": 2,
        "flanges": [{"length": length} for length in (22, 27, 14)],
        "bends": [
            {"inside_radius": 2.7, "angle_deg": -35, "k_factor": 0.40},
            {"inside_radius": 4.5, "angle_deg": 67, "k_factor": 0.35},
        ],
        "holes": [{"flange": 3, "offset": 5.5, "across": 9, "radius": 2}],
    }
    scaled = original | {
        "width": original["width"] * 1000,
        "thickness": original["thickness"] * 1000,
        "flanges": [{"length": row["length"] * 1000} for row in original["flanges"]],
        "bends": [
            row | {"inside_radius": row["inside_radius"] * 1000} for row in original["bends"]
        ],
        "holes": [{"flange": 3, "offset": 5500, "across": 9000, "radius": 2000}],
    }
    plan = compile_model(
        {
            "version": "model.v1",
            "unit": "um",
            "features": {"guard": scaled},
            "parts": {"guard": {"body": "guard", "density_kg_m3": 2700}},
            "occurrences": {"guard": {"part": "guard", "origin": [0, 0, 0]}},
        }
    )
    assert plan["model"]["features"]["guard"] == original
    solid = evaluate(plan["model"]["features"], plan["order"])["guard"]
    center_path = 22 + 27 + 14 + math.radians(35) * 3.7 + math.radians(67) * 5.5
    assert solid.Volume() == pytest.approx((24 * center_path - math.pi * 2**2) * 2)

import asyncio
import json
import math
import os
import subprocess
import sys
from copy import deepcopy
from uuid import uuid4
from zipfile import ZipFile

import ezdxf
import pytest

from examples.formed_fixture import PROJECT, fixture, replay
from mccad.project_archive import restore_file
from mccad.revisions import Read, compile_model, read
from mccad.solids import evaluate


def test_formed_fixture_keeps_editable_history_and_verified_flat_pattern(tmp_path, monkeypatch):
    work = tmp_path / "work"
    trace = asyncio.run(replay(work))
    assert trace["blocked"]["interference_count"] == 1
    assert trace["exported"]["solids"] == 5
    assert trace["clearance"]["distance_mm"] == pytest.approx(trace["analytic_clearance_mm"])
    assert trace["clearance"]["distance_mm"] < trace["radial_clearance_mm"]
    assert trace["blank"]["geometry"] == "empty"
    assert trace["repaired"]["base"] != trace["exported"]["revision"]

    flat = trace["flat_patterns"]["parts"][0]
    expected_length = 18 + 12 + (2.5 + 0.42 * 1.5) * math.pi / 2
    assert flat["flat_length_mm"] == pytest.approx(expected_length)
    folder = work / "v2" / trace["exported"]["run"]
    model = ezdxf.readfile(folder / flat["flat_file"]).modelspace()
    bend = model.query('LINE[layer=="BEND_UP"]')[0]
    assert bend.dxf.start.x == pytest.approx(18 + (expected_length - 30) / 2)
    assert bend.dxf.end.y == 20

    project_file = tmp_path / "probe-seat-fixture.mccad"
    with ZipFile(work / "formed-fixture.zip") as archive:
        project_file.write_bytes(archive.read(project_file.name))
    restored_workspace = tmp_path / "restored"
    monkeypatch.setenv("MCCAD_OUT", str(restored_workspace))
    restored = restore_file(project_file)
    head = trace["exported"]["revision"]
    assert restored["head"] == head
    assert (
        read(Read(project=PROJECT))["source"]["graph"]["features"]["guide"]["sections"][0]["radius"]
        == 3.75
    )

    edit = {
        "action": "dimension",
        "turn": uuid4().hex,
        "context": {"project": PROJECT, "base": head, "selection": "tab"},
        "edit": {
            "op": "feature.dimension",
            "id": "tab",
            "dimension": "angle_deg",
            "value": {"value": 110, "unit": "deg"},
        },
    }
    result = subprocess.run(
        [sys.executable, "-m", "mccad.desktop_chat"],
        text=True,
        input=json.dumps(edit),
        capture_output=True,
        check=True,
        env=dict(os.environ),
        timeout=90,
    )
    event = next(
        row for line in result.stdout.splitlines() if (row := json.loads(line))["event"] == "option"
    )
    assert event["option"]["ready"] and event["option"]["label"] == "angle to 110 deg"
    assert read(Read(project=PROJECT))["revision"] == head


@pytest.mark.parametrize(
    ("name", "change", "diagnostic"),
    [
        ("seat", {"profile": [[-2, 0], [4, 0], [4, 8], [2, 8]]}, "REVOLVE_RADIUS"),
        ("tube", {"path": [{"kind": "arc", "via": [5, 0, 0], "end": [10, 0, 0]}]}, "SWEEP_ARC"),
        (
            "guide",
            {
                "sections": [
                    {"kind": "circle", "z": 5, "center": [0, 0], "radius": 4},
                    {"kind": "circle", "z": 5, "center": [0, 0], "radius": 5},
                ]
            },
            "LOFT_ORDER",
        ),
        ("tab", {"k_factor": 0.55}, "SHEET_K_FACTOR"),
    ],
)
def test_formed_validation_rejects_damaged_parameters_before_the_kernel(name, change, diagnostic):
    graph = fixture()["graph"]
    graph["features"][name].update(change)
    with pytest.raises(ValueError, match=diagnostic):
        compile_model(graph)


def test_sweep_rejects_nontangent_path_and_intersection_tracks_inputs():
    graph = deepcopy(fixture()["graph"])
    graph["features"]["tube"]["path"][2]["end"] = [25, 22, 0]
    plan = compile_model(graph)
    with pytest.raises(ValueError, match="SWEEP_TANGENCY"):
        evaluate(plan["model"]["features"], plan["order"])
    intersection = {
        "left": {"op": "box", "origin": [0, 0, 0], "size": [3, 4, 5]},
        "right": {"op": "box", "origin": [1, 1, 1], "size": [4, 4, 4]},
        "common": {"op": "intersect", "left": "left", "right": "right"},
    }
    plan = compile_model(
        {
            "version": "model.v1",
            "unit": "mm",
            "features": intersection,
            "parts": {"trimmed": {"body": "common", "density_kg_m3": 2700}},
            "occurrences": {"trimmed": {"part": "trimmed", "origin": [0, 0, 0]}},
        }
    )
    assert plan["order"][-1] == "common"
    assert evaluate(plan["model"]["features"], plan["order"])["common"].Volume() == pytest.approx(
        24
    )

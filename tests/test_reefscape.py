import json

import numpy as np
import pytest
from starlette.testclient import TestClient

from examples.picture_parts import bracket
from examples.reefscape import request
from examples.three_views import side
from mccad.assembly_edit import installed
from mccad.http import app
from mccad.imports import install
from mccad.picture import ImageDesign, ImagePreview, image_to_cad, image_trace
from mccad.robot_field import FieldTest, route
from mccad.robot_fleet import (
    ExportHybrid,
    FleetStudy,
    conflict_intervals,
    robot_hybrid_export,
    rotation,
)
from mccad.robot_systems import Beam, beam_check, role


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "work"))
    monkeypatch.setenv("MCCAD_TOKEN", "local-test")


def test_roles():
    assert role("_CB_CollectorPivotV2:1")[0] == "intake"
    assert role("IMU Assembly")[0] == "electrical"
    assert role("FOV")[0] == "reference"
    assert role("armature")[0] == "unknown"
    assert role("CB_Indexer2_PCPlate1")[0] == "transfer"


def test_right_handed_and_bounded():
    m = rotation("+y", "-z")
    assert np.linalg.det(m) == 1.0
    assert (m @ np.array([2, 1, -3])).tolist() == [1, 2, 3]
    with pytest.raises(ValueError, match="perpendicular"):
        rotation("+y", "-y")
    with pytest.raises(ValueError, match="Duplicate"):
        FleetStudy.model_validate(request() | {"lift_mm": [1, 1]})


def test_intervals():
    a = np.array([[0, 0, 0, 10, 10, 10], [15, 20, 0, 25, 30, 10]])
    b = np.array([[1, 1, 0, 4, 5, 3]])
    low, high, i, j = conflict_intervals(a, b, 0, 1)
    assert i.tolist() == j.tolist() == [0]
    assert (low[0], high[0]) == (-5, 10)
    assert not len(conflict_intervals(a, b, 12, 1)[0])


def test_cantilevers():
    thin = beam_check(280, 12, 6, 5, Beam())
    normal = beam_check(280, 12, 18, 5, Beam())
    assert thin["consistent"] and normal["consistent"]
    assert "fatigue" in thin["failures"] and "deflection" in thin["failures"]
    assert normal["failures"] == [] and normal["miner_damage"] < 1
    assert normal["tip_mm"] == pytest.approx(1.141817, abs=1e-6)
    assert beam_check(400, 4, 3, 40, Beam())["miner_damage"] is None


def field(**kwargs):
    return FieldTest(
        **(
            {
                "mass_kg": 55,
                "rear_m": 0.86,
                "front_m": 0.93,
                "half_width_m": 0.454,
                "pickup_x_m": 0.81,
                "release_x_m": 1.15,
                "release_z_m": 0.68,
            }
            | kwargs
        )
    )


def test_travel():
    t = route(field())
    assert t["collected"] == 2 and t["scored"] == 3 and t["coral_points"] == 9
    assert t["frames"][-1]["on_floor"] == []
    assert any(f["phase"] == "flight" for f in t["frames"])
    assert all(a["t_s"] <= b["t_s"] for a, b in zip(t["frames"], t["frames"][1:]))
    assert route(field(pickup_x_m=0.61))["scored"] == 1
    assert route(field(pickup_x_m=0.61, routine={"retarget_pickups": True}))["scored"] == 3
    assert route(field(pickup_enabled=False))["collected"] == 0
    assert route(field(release_z_m=0.23))["scored"] == 0
    assert route(field(routine={"duration_s": 1.0}))["state"] == "time limit"


def test_swept_block():
    test = field(routine={"start": [1.0, 4.0], "actions": [{"xy": [7.0, 4.0]}]})
    assert route(test)["state"] == "obstructed route"
    assert route(field(routine={"blockers": [[6.2, 5.5]]}))["state"] == "obstructed route"


def test_http():
    with TestClient(app, headers={"Authorization": "Bearer local-test"}) as client:
        check = client.post(
            "/v2/robots/mount",
            json={"length_mm": 280, "width_mm": 12, "height_mm": 18, "load_kg": 5},
        )
        assert check.json()["consistent"]
        trial = client.post("/v2/robots/field", json=field().model_dump())
        assert trial.json()["summary"]["scored"] == 3


def test_empty_product(tmp_path):
    import cadquery as cq

    from mccad.exchange import collect_rows

    skipped = []
    rows = [
        ("1", 1, ["empty"], cq.Location(), cq.Compound.makeCompound([])),
        ("2", 2, ["box"], cq.Location(), cq.Solid.makeBox(1, 2, 3)),
    ]
    defs, occ = collect_rows(rows, tmp_path, empty=skipped)
    assert len(occ) == len(defs) == 1 and skipped[0]["id"] == "1:0"
    with pytest.raises(ValueError):
        collect_rows(rows[:1], tmp_path, empty=[])


@pytest.mark.fea
def test_third_view():
    raw = bracket()
    source = image_trace(ImageDesign(**raw))["source"]
    raw.update(right={"drawing": side()})
    wrong = image_to_cad(
        ImagePreview(**(raw | {"mode": "proposal", "proposal": source, "key": "wrong"}))
    )
    assert not wrong["can_commit"] and not wrong["image_check"]["checks"]["right_silhouette"]
    correct = image_to_cad(ImagePreview(**raw, key="right"))
    assert correct["can_commit"] and correct["image_check"]["right"]["iou"] > 0.97
    assert "right-match.png" in correct["sha256"]


@pytest.mark.motion
def test_exchange_study_and_export(tmp_path):
    import cadquery as cq

    pytest.importorskip("mujoco")
    robots = []
    for i in range(2):
        assy = cq.Assembly(name="machine")
        assy.add(cq.Solid.makeBox(600 + i * 5, 500, 100, (-300, -250, 20)), name="drivetrain")
        assy.add(cq.Solid.makeBox(60, 440, 50, (585, -220, 10)), name="collector")
        path = tmp_path / f"machine{i}.step"
        assy.export(str(path))
        source = install(path)
        key = next(
            p["id"] for p in installed(source)["instances"] if "collector" in p["names"][-1].lower()
        )
        robots.append(
            {
                "id": f"bot{i}",
                "source": source,
                "modules": [key],
                "pickup": key,
                "ground_center_mm": [0, 0, 0],
                "retained_kg": 45,
                "module_kg": 4,
                "track_mm": 480,
                "wheelbase_mm": 540,
                "release_x_m": 1.15,
                "release_z_m": 0.68,
            }
        )
    data = {
        "robots": robots,
        "shift_mm": [0, 200],
        "lift_mm": [0],
        "rail_width_mm": [20],
        "rail_height_mm": [18],
    }
    with TestClient(app, headers={"Authorization": "Bearer local-test"}) as client:
        r = client.post("/v2/robots/fleet", json=data)
        assert r.status_code == 200, r.text
    result = r.json()
    assert result["summary"]["count"] == 4
    params = ExportHybrid(
        handle=result["handle"], candidate=result["summary"]["finalists"][0]["id"], format="both"
    )
    exported = robot_hybrid_export(params)
    assert exported["summary"]["verified_poses"] == 2
    assert {"assembly.step", "assembly.glb", "design-checks.json"} <= exported["sha256"].keys()
    assert not exported["summary"]["proposed_rails_installed"]
    work = tmp_path / "work" / "v2" / result["run"] / "candidates.json"
    work.write_text(json.dumps([]))
    with pytest.raises(ValueError):
        robot_hybrid_export(params)


@pytest.mark.fea
def test_product_from_component_views():
    def drawing(x, y):
        return {
            "width": x + 40,
            "height": y + 40,
            "loops": [[[20, 20], [19 + x, 20], [19 + x, 19 + y], [20, 19 + y]]],
        }

    raw = {
        "mode": "assembly",
        "view": "front",
        "drawing": drawing(400, 160),
        "project": "laminate",
        "width_mm": 100,
        "components": [
            {
                "name": "base",
                "drawing": drawing(400, 220),
                "width_mm": 100,
                "thickness_mm": 12,
                "origin_mm": [0, 0, 0],
            },
            {
                "name": "cap",
                "drawing": drawing(400, 220),
                "width_mm": 100,
                "thickness_mm": 28,
                "origin_mm": [0, 0, 12],
            },
        ],
    }
    result = image_to_cad(ImagePreview(**raw, key="combined"))
    assert result["can_commit"]
    assert set(result["image_check"]["components"]) == {"base", "cap"}
    raw["components"][1].pop("thickness_mm")
    with pytest.raises(ValueError, match="dimensions"):
        image_trace(ImageDesign(**raw))

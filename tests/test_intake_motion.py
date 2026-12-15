import json
import math

import numpy as np
import pytest
from starlette.testclient import TestClient

from examples.intake_motion import case
from mccad.articulation import Mechanism
from mccad.assembly_edit import installed
from mccad.http import app
from mccad.imports import install
from mccad.intake_mount import make_bridge, snap
from mccad.intake_sweep import apply, matcher, polydata, rotation
from mccad.robot_video import SideCalibration, VideoReview, angle_check, robot_video_review


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "work"))
    monkeypatch.setenv("MCCAD_TOKEN", "local-test")


def test_rigid_transform_and_contacts():
    point = np.array([[60.0, 1.0, 10.0]])
    np.testing.assert_allclose(apply(point, rotation(90, [20, 10])), [[20.0, 1.0, 50.0]])
    a = polydata(np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0]]), np.array([[0, 1, 2]]))
    b = polydata(np.array([[1, 0, -1], [1, 0, 1], [1, 2, 0]]), np.array([[0, 1, 2]]))
    contact = matcher(a, b)
    assert contact(np.eye(4))
    assert not contact(rotation(0, offset=[0, 1.1]))


def test_assembly_config_and_mount():
    token = "0" * 32 + "." + "a" * 64
    for n in ["971", "2046", "short", "lower", "971-2046", "2046-971", "shallow"]:
        Mechanism(**case(token, n))
    spec = Mechanism(**case(token, "971-2046")).mounts[0]
    a = [(203.0, 355.0), (228.0, 355.0)]
    b = [(492.0, 317.0), (517.0, 317.0)]
    m = make_bridge(a, b, 99.0, 131.0, spec)
    assert m.Volume() > 0 and len(m.Solids()) == 1
    assert snap(m, 99.0, a) == a
    with pytest.raises(ValueError):
        snap(m, 99.0, [(203.3, 355), a[1]])


def test_obscured_and_calibrated():
    raw = {
        "clip_id": "bench-1",
        "view": "oblique",
        "fps": 120,
        "trials": [
            {"event": "attempt", "start_frame": 0, "end_frame": 60, "result": "miss"},
            {
                "event": "attempt",
                "start_frame": 60,
                "end_frame": 110,
                "result": "received",
                "continuous_visibility": True,
            },
        ],
    }
    review = robot_video_review(VideoReview(**raw))
    assert review["counts"] == {"unknown": 1, "received": 1}
    assert (
        review["received_fraction_visible_only"] == 1
        and review["observations"][0]["elapsed_s"] == 0.5
    )
    cal = SideCalibration(pivot=[100, 100], reference=[200, 100], reference_deg=170)
    assert angle_check(cal, [100, 0], -100)["difference_from_stop_deg"] == 0
    assert "unresolved" in angle_check(cal, [101, 10], 0)
    with pytest.raises(ValueError):
        VideoReview(**raw, calibration=cal)
    raw["trials"][1]["start_frame"] = 55
    with pytest.raises(ValueError):
        VideoReview(**raw)


@pytest.mark.motion
def test_articulated_round_trip(tmp_path):
    import cadquery as cq

    pytest.importorskip("mujoco")
    robots = []
    for i in range(2):
        a = cq.Assembly(name="rig")
        a.add(cq.Solid.makeBox(500 + i, 400, 100, (-250, -200, 5)), name="base")
        for name, x, y, z, l in [
            ("shaftL", 400, -180, 150, 10),
            ("shaftR", 400, 170, 150, 10),
            ("lower", 590, -150, 20, 300),
            ("upper", 610, -150, 150, 300),
        ]:
            a.add(cq.Solid.makeCylinder(10, l, (x, y, z), (0, 1, 0)), name=name)
        path = tmp_path / f"{i}.step"
        a.export(str(path))
        source = install(path)
        keys = {p["names"][-1]: p["id"] for p in installed(source)["instances"]}
        robots.append(
            {
                "id": f"rig{i}",
                "source": source,
                "modules": [v for k, v in keys.items() if k != "base"],
                "pickup": keys["lower"],
                "ground_center_mm": [0, 0, 0],
                "retained_kg": 42,
                "module_kg": 3,
                "track_mm": 480,
                "wheelbase_mm": 490,
                "release_x_m": 1.15,
                "release_z_m": 0.68,
            }
        )
    with TestClient(app, headers={"Authorization": "Bearer local-test"}) as client:

        def post(path, data):
            response = client.post("/v2/robots/" + path, json=data)
            assert response.status_code == 200, response.text
            return response.json()

        fleet = post(
            "fleet",
            {
                "robots": robots,
                "shift_mm": [0],
                "lift_mm": [0],
                "rail_width_mm": [20],
                "rail_height_mm": [18],
            },
        )
        cfg = {
            "study": fleet["handle"],
            "candidate": "parent-rig1",
            "receiver_ref": keys["base"],
            "receiver_xz_mm": [262, 192],
            "hinge": {
                "axis": [keys["shaftL"], keys["shaftR"]],
                "moving": [keys["lower"], keys["upper"]],
                "stow_deg": 48,
                "deploy_deg": 0,
                "upper": keys["upper"],
                "lower": keys["lower"],
                "upper_core_radius_mm": 10,
                "lower_core_radius_mm": 10,
                "upper_radius_mm": 41,
                "lower_radius_mm": 10,
                "exit_xz_mm": [392, 180],
            },
        }
        a = post("articulate", cfg)
        assert a["summary"]["sample_count"] == 13 and a["summary"]["adjusted"]["collected"] == 0
        assert {"motion.json", "handoff.json", "assembly.glb", "mounts.json"} <= a["sha256"].keys()
        q = {"handle": a["handle"], "frame": 0, "format": "both"}
        pose = post("motion/pose", q)
        assert pose["summary"]["verified_poses"] == 5 and pose["summary"]["angle_deg"] == 48
        assert client.post("/v2/robots/motion/pose", json=q | {"frame": 13}).status_code >= 400
        b = post("articulate", cfg | {"candidate": "parent-rig0"})
        assert len(post("motion/compare", {"handles": [a["handle"], b["handle"]]})["results"]) == 2
        assert (
            client.post(
                "/v2/robots/motion/compare", json={"handles": [a["handle"]] * 2}
            ).status_code
            >= 400
        )
        entry = {
            "clip_id": "test",
            "view": "locked-side",
            "same_revision": True,
            "motion": a["handle"],
            "fps": 60,
            "calibration": {"pivot": [80, 80], "reference": [150, 80], "reference_deg": 0},
            "trials": [
                {
                    "start_frame": 0,
                    "end_frame": 60,
                    "event": "deployment",
                    "continuous_visibility": True,
                    "stop_marker": [150, 80],
                }
            ],
        }
        assert post("video/review", entry)["observations"][0]["pose"]["angle_deg"] == 0
        folder = tmp_path / "work" / "v2" / a["run"]
        assert a["handle"] not in (folder / "config.json").read_text()
        data = json.loads((folder / "motion.json").read_text())
        assert math.isclose(data["frames"][-1]["minimum_z_mm"], 10, abs_tol=0.05)
        (folder / "motion.json").write_text("{}")
        assert client.post("/v2/robots/motion/pose", json=q).status_code >= 400

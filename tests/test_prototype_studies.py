"""Use non-robot fixtures for the full MCP and HTTP workflows."""

import asyncio
import hashlib
import shutil

import numpy as np
import pytest
from starlette.testclient import TestClient

from mccad.experiments import GuideObserve, GuideStudy, SignalSync
from mccad.http import app

HANDLE = "1" * 32 + "." + "0" * 64
encoder = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg pair required"
)


def test_pose_registration_and_ambiguity():
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    from mccad.rig_tracking import angle, match_layout, pose, transform

    xy = np.array([[0, 0], [85, 42], [20, 66], [105, 25], [35, 13], [40, 49]])
    m = np.array([[2, 1, 14], [1, -2, 231], [0, 0, 1]])
    dots = transform(m, xy)[::-1]
    det = match_layout(xy, [[x, y, 6.7] for x, y in dots], 3, 2)
    assert np.allclose(det[0], m)
    assert det[1] < 0.001
    symmetric = [[0, 0], [50, 0], [100, 0], [0, 50], [50, 50], [100, 50]]
    assert match_layout(symmetric, [[x, y, 5] for x, y in symmetric], 5, 0.2) is None
    assert pose([[0, 0], [5, 0]], [[2, 2], [2, 13]], 0.1) is None
    assert angle(pose([[0, 0], [5, 0]], [[2, 2], [2, 7]], 0.1)) == pytest.approx(90)


def test_log_clock_and_missing_data():
    pytest.importorskip("cv2")
    from examples.rig_review import signals
    from mccad.signal_review import align

    cfg = SignalSync(handle=HANDLE, **signals())
    clock, data = align(cfg, [0, 2.15, 4.9, 6.1])
    assert clock["rate"] == pytest.approx(1.001)
    assert [x["state"] for x in data] == ["moving", "slow with high current", "unknown", "unknown"]
    cfg.samples[1].t = cfg.samples[0].t
    with pytest.raises(ValueError, match="increase"):
        align(cfg, [0.0])
    cfg.ties[1].log_s += 10
    with pytest.raises(ValueError, match="drift"):
        align(cfg, [0.0])


def test_no_bridging_track_loss():
    pytest.importorskip("cv2")
    from mccad.guide_observation import crossings

    cfg = GuideObserve(
        handle=HANDLE,
        entry_px=[10, 30],
        exit_px=[50, 30],
        diameter_mm=15,
        diameter_px=12,
        half_width_px=22,
        holdout_from_s=1.2,
    )
    records = [
        {"i": i, "spots": [{"area": 112, "point": [i * 6, 30], "track": 1}]} for i in range(12)
    ]
    info = {"start_s": 0.0, "fps": 10}
    assert crossings(cfg, info, records)[0]["elapsed_s"] == pytest.approx(2 / 3)
    records[5]["spots"] = []
    assert crossings(cfg, info, records) == []


def geometry(handle):
    return {
        "handle": handle,
        "outer": [
            [-1, -0.82],
            [0.15, -0.81],
            [0.73, -0.7],
            [1.26, -0.5],
            [1.56, -0.03],
            [1.66, 0.65],
            [1.66, 1.8],
        ],
        "inner": [[-1, 0.71], [0, 0.71], [0.23, 0.95], [0.29, 1.8]],
        "height_mm": 9,
        "thickness_mm": 1.2,
        "outlet_x": 0.95,
        "turn_x": 0.91,
        "finish_y": 1.42,
        "variations": 4,
        "offset_limit": 0.13,
        "loads": [1, 2],
        "seed": 220,
        "evaluation_pairs": 3,
        "deadline_s": 5,
    }


def test_invalid_guide_and_matched_trials():
    pytest.importorskip("mujoco")
    pytest.importorskip("shapely")
    from mccad.guide_physics import cases, simulate, valid, variants

    cfg = GuideStudy(**geometry(HANDLE))
    assert not valid(cfg.inner, cfg.inner, 0.04, cfg)
    assert valid(cfg.outer, cfg.inner, 0.04, cfg)
    a = cases(120, 2, cfg.loads, cfg, 1.2)
    assert a == cases(120, 2, cfg.loads, cfg, 1.2)
    assert a != cases(121, 2, cfg.loads, cfg, 1.2)
    for _, pts, _ in variants(cfg, 0.04):
        assert pts[0] == cfg.outer[0] and pts[-1] == cfg.outer[-1]
        assert np.linalg.norm(np.array(pts) - cfg.outer, axis=1).max() <= cfg.offset_limit + 1e-10
    full = simulate(cfg, cfg.outer, 0.04, a[0])
    fine = simulate(cfg, cfg.outer, 0.04, a[0], refine=2)
    assert full["delivered"] == fine["delivered"] == 1


@encoder
def test_rig_over_mcp(tmp_path):
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    from examples.rig_review import run

    rig, log = asyncio.run(run(tmp_path / "work", tmp_path / "arm", None))
    assert rig["registered"] == 120
    assert rig["tracked"]["Follower"] == 114
    assert log["log_unknown"] == 9
    assert log["longest"][0]["start_s"] == pytest.approx(2.1)
    assert log["longest"][0]["end_s"] == pytest.approx(3.1)
    assert (tmp_path / "arm" / "observed.step").stat().st_size > 5000


@encoder
def test_roller_table_http(tmp_path, monkeypatch):
    cv = pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    pytest.importorskip("mujoco")
    pytest.importorskip("shapely")
    from examples.rig_review import signals
    from mccad.video_frames import writer

    monkeypatch.setenv("MCCAD_TOKEN", "study-test")
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    mov = tmp_path / "test.mp4"
    with writer(mov, 360, 200, 15) as stream:
        for i in range(96):
            im = np.full((200, 360, 3), 238, np.uint8)
            cv.circle(im, (100 + 5 * (i % 24), 105), 20, (0, 195, 0), -1)
            stream.write(im.tobytes())
    payload = mov.read_bytes()
    key = hashlib.sha256(payload).hexdigest()
    with TestClient(app, headers={"Authorization": "Bearer study-test"}) as c:

        def call(route, payload, code=200):
            r = c.post("/v2/" + route, json=payload)
            assert r.status_code == code, r.text[:260]
            return r.json()

        assert c.put("/v2/uploads/video/" + key, content=payload).status_code == 200
        initial = call(
            "video/track",
            {
                "clip": {"sha256": key, "size": len(payload), "format": "video"},
                "fps": 15,
                "color": {"rgb": "#00c300"},
                "max_step_px": 20,
                "zones": [{"name": "Carrier", "box": [121, 90, 150, 120]}],
            },
        )
        observed = call(
            "guide/observe",
            {
                "handle": initial["handle"],
                "entry_px": [135, 105],
                "exit_px": [165, 105],
                "diameter_mm": 30,
                "diameter_px": 40,
                "half_width_px": 25,
                "holdout_from_s": 3.2,
                "snippets": 1,
            },
        )
        assert observed["summary"]["groups"]["test"]["count"] == 2
        args = geometry(observed["handle"])
        result = call("guide/study", args)
        assert result["summary"]["models"] == 5 and result["summary"]["attempted"] == 9
        assert all(
            f in result["sha256"]
            for f in [
                "search.csv",
                "reference.step",
                "compare.mp4",
                "prediction.mp4",
                "outline.jpg",
                "calibration.json",
            ]
        )
        import json
        from pathlib import Path

        spec = json.loads(Path("examples/round-goods.json").read_bytes())
        material = call("material/identify", spec["material_identify"])
        request = spec["transfer_3d"] | {
            "handle": result["handle"],
            "passages": observed["handle"],
            "material_handle": material["handle"],
            "comparisons": 3,
            "fit_candidates": 8,
            "sensitivity_fits": 2,
        }
        call("transfer/3d", request | {"passages": initial["handle"]}, 422)
        contact = call("transfer/3d", request)
        assert contact["summary"]["material"] == "synthetic"
        assert contact["summary"]["fitting"]["test_count"] == 2
        assert "line.mp4" in contact["sha256"]
        assert "sensitivity.json" in contact["sha256"]
        saved = (tmp_path / "v2" / contact["run"] / "settings.json").read_text()
        assert all(v["handle"] not in saved for v in [result, observed, material])
        redesign = call(
            "transfer/redesign",
            spec["transfer_redesign"] | {"handle": contact["handle"], "candidates": 4},
        )
        assert "proposal.step" in redesign["sha256"] and "bed-check.mp4" in redesign["sha256"]
        assert redesign["summary"]["controls"][-1]["label"] == "bed alone"
        from examples.roller_table import build, requests
        from mccad.imports import AssemblyReview, install
        from mccad.imports import review as catalog

        cad = tmp_path / "table.step"
        build(cad)
        digest = install(cad)
        bank = requests(catalog(AssemblyReview(source=digest))["items"])
        survey = call("roller/survey", bank["roller_survey"] | {"source": digest})
        assert survey["summary"]["measured"] == 6
        assert survey["summary"]["opposing_pairs"][0]["land_gap_mm"] == pytest.approx(28)
        assert "survey.mp4" in survey["sha256"] and "contacts.step" in survey["sha256"]
        pair = bank["roller_compare"] | {
            "handle": contact["handle"],
            "survey_handle": survey["handle"],
        }
        call("roller/compare", pair | {"survey_handle": initial["handle"]}, 422)
        study = call("roller/compare", pair)
        assert {"comparison.mp4", "fit.mp4", "mounting.json", "reference-review.step"} <= study[
            "sha256"
        ].keys()
        assert study["summary"]["initial"]["min_initial_guide_clearance_mm"] > 0
        assert all(
            r["attempts"] == r["eventual"] + r["remaining"] + r["lost"]
            for r in study["summary"]["nominal"]
        )
        assert (
            survey["handle"] not in (tmp_path / "v2" / study["run"] / "settings.json").read_text()
        )
        case = bank["roller_recovery"] | {
            "handle": survey["handle"],
            "material_handle": material["handle"],
        }
        call("roller/recovery", case | {"handle": contact["handle"]}, 422)
        recovery = call("roller/recovery", case)
        assert len(recovery["summary"]["scores"]) == 2
        assert recovery["summary"]["material"] == "synthetic"
        assert "recovery.mp4" in recovery["sha256"]
        proposal = bank["roller_redesign"] | {"handle": recovery["handle"]}
        design = call("roller/redesign", proposal)
        assert design["summary"]["simulated_candidates"] >= 3
        assert {"fit.json", "guides.mp4", "redesign.mp4", "scores.csv"} <= design["sha256"].keys()
        assert design["summary"]["lead"] + ".step" in design["sha256"]
        assert all(
            r["eventual"] + r["lost"] + r["remaining"] == r["attempts"]
            for r in design["summary"]["scores"]
        )
        replay_request = {
            "handle": recovery["handle"],
            "index": 0,
            "design_handle": design["handle"],
        }
        call("roller/replay", replay_request | {"index": 500}, 422)
        replay = call("roller/replay", replay_request)
        assert "resolution.mp4" in replay["sha256"]
        assert len(replay["summary"]["scores"]) == 8
        assert (
            design["handle"] not in (tmp_path / "v2" / replay["run"] / "settings.json").read_text()
        )
        blocked = call(
            "roller/redesign",
            proposal | {"bottom_mm": 0, "rails": [{"stations_mm": [[0, 55, 55], [38, 55, 55]]}]},
        )
        assert not blocked["summary"]["finalists"] and not any(
            f.endswith(".step") for f in blocked["sha256"]
        )
        review = call(
            "video/signals",
            signals() | {"handle": initial["handle"], "window": {"start_s": 1, "end_s": 4}},
        )
        assert review["summary"]["interval_count"] == 1
        call("guide/study", geometry(initial["handle"]), 422)
        root = tmp_path / "v2" / observed["run"]
        (root / "crossings.json").write_bytes(b"[]")
        call("guide/study", args, 422)

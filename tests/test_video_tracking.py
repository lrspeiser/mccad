"""Exercise image measurements, evidence integrity and independent STEP registration."""

import asyncio
import hashlib
import json
import shutil

import numpy as np
import pytest
from starlette.testclient import TestClient

from mccad.http import app
from mccad.video import VideoTrack
from mccad.video_events import diagnose

clip = {"format": "video", "sha256": "0" * 64, "size": 400}
needs_encoder = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="requires ffmpeg"
)


def test_hidden_and_inactive_do_not_count_as_delays():
    cfg = VideoTrack(
        clip=clip,
        zones=[
            {"name": "A", "box": [0, 0, 12, 12]},
            {"name": "B", "box": [14, 0, 25, 12]},
        ],
        transfers=[
            {
                "upstream": "A",
                "downstream": "B",
                "max_gap_s": 0.3,
                "active": [{"start_s": 0.2, "end_s": 1.4}],
            }
        ],
    )
    records = [
        {"zones": {"A": 1, "B": v}, "crowded": False, "spots": [], "i": i}
        for i, v in enumerate([0, 0, 0, 0, None, 0, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0])
    ]
    d = diagnose(cfg, {"start_s": 0, "end_s": 1.6, "fps": 10}, records)
    assert d["zones"]["B"]["complete_intervals"] == 1
    assert d["zones"]["B"]["unknown_samples"] == 1
    assert [(e["start_s"], e["end_s"]) for e in d["events"]] == [(0.5, 0.8), (1, 1.4)]
    with pytest.raises(ValueError):
        VideoTrack(clip=clip, transfers=[{"upstream": "A", "downstream": "B"}])


def test_alignment_dropouts_and_template_ambiguity():
    cv = pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    from mccad.video_tracks import Tracker

    info = {"width": 260, "height": 180}
    ref = np.random.default_rng(45).integers(5, 160, (180, 260), np.uint8)
    ref = cv.cvtColor(ref, cv.COLOR_GRAY2BGR)
    cv.circle(ref, (103, 95), 13, (0, 0, 255), -1)
    cfg = VideoTrack(
        clip=clip,
        anchors=[[10, 5, 240, 75]],
        color={"rgb": "#ff0000"},
        zones=[{"name": "seat", "box": [95, 89, 110, 103]}],
    )
    tr = Tracker(cfg, info, ref)
    a = tr.measure(ref, 0)
    b = tr.measure(np.roll(ref, 5, axis=1), 1)
    assert a["spots"][0]["track"] == b["spots"][0]["track"]
    assert np.allclose(b["spots"][0]["point"], [103, 95], atol=0.5)
    assert tr.measure(np.zeros_like(ref), 2)["zones"]["seat"] is None
    assert tr.measure(ref, 3)["spots"][0]["track"] != a["spots"][0]["track"]
    duplicate = ref.copy()
    duplicate[75:116, 150:191] = ref[75:116, 83:124]
    cfg = VideoTrack(clip=clip, template=[83, 75, 124, 116], zones=cfg.zones)
    tr = Tracker(cfg, info, ref)
    assert tr.measure(ref, 0)["spots"]
    assert tr.measure(duplicate, 1)["zones"]["seat"] is None
    assert Tracker(VideoTrack(clip=clip), info, ref).measure(ref, 0)["spots"] == []


def test_unregistered_and_lost_motion_do_not_certify():
    pytest.importorskip("cv2")
    from mccad.video_cad import calibration, check

    points = [[5, 5], [100, 5], [100, 100], [5, 100], [50, 50]]
    c = VideoTrack(
        clip=clip,
        cad={
            "source": "b" * 64,
            "same_revision": True,
            "moving": "1.4:0",
            "start_marker_mm": [50, 50],
            "expected_delta_mm": [40, 0],
            "tolerance_mm": 1,
            "landmarks": [{"pixel": p, "xy_mm": p} for p in points],
        },
    ).cad
    records = [
        {
            "i": i,
            "crowded": False,
            "spots": [{"track": 1, "point": [50, 50]}] if i else [],
            "registration_p90_px": 0,
        }
        for i in range(20)
    ]
    assert check(c, records, {"width": 110, "height": 110}, None)["state"] == "inconclusive"
    c.landmarks[-1].pixel[0] += 8
    with pytest.raises(ValueError, match="registration check"):
        calibration(c, 110, 110)


@needs_encoder
def test_video_http(tmp_path, monkeypatch):
    cv = pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    from mccad.video_frames import writer

    monkeypatch.setenv("MCCAD_TOKEN", "local-test")
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    movie = tmp_path / "source.mp4"
    with writer(movie, 320, 180, 10) as stream:
        for i in range(30):
            image = np.zeros((180, 320, 3), np.uint8)
            cv.circle(image, (15 + 10 * i, 100), 20, (0, 255, 0), -1)
            stream.write(image.tobytes())
    data = movie.read_bytes()
    cid = hashlib.sha256(data).hexdigest()
    req = {"clip": {"size": len(data), "sha256": cid, "format": "video"}}
    with TestClient(app, headers={"Authorization": "Bearer local-test"}) as client:

        def post(op, payload, code=200):
            resp = client.post("/v2/video/" + op, json=payload)
            assert resp.status_code == code, resp.text[:350]
            return resp.json()

        assert client.put("/v2/uploads/video/" + cid, content=data).status_code == 200
        sheet = post("inspect", req | {"times_s": [0, 1]})
        assert "sheet.jpg" in sheet["sha256"]
        post("inspect", req | {"times_s": [31]}, 422)
        post("replay", {"handle": sheet["handle"]}, 422)
        measured = post(
            "track",
            req
            | {
                "color": {"rgb": "#00ff00"},
                "fps": 10,
                "zones": [{"name": "exit", "box": [150, 90, 170, 110]}],
            },
        )
        assert measured["summary"]["zones"]["exit"]["complete_intervals"] == 1
        assert measured["summary"]["continuous_tracks"] == 1
        assert measured["summary"]["cad"]["state"] == "unregistered"
        remake = {"handle": measured["handle"], "windows": [{"start_s": 1, "end_s": 2}]}
        replay = post("replay", remake)
        assert "annotated.mp4" in replay["sha256"]
        assert replay["summary"]["samples"] == 10
        root = tmp_path / "v2" / measured["handle"].split(".")[0]
        (root / "observations.json").write_bytes(b"[]")
        post("replay", remake, 422)


@needs_encoder
def test_slide_mcp(tmp_path):
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    from examples.video_carriage import run

    folder = tmp_path / "study"
    asyncio.run(run(tmp_path / "work", folder, None))
    for case, expected in [("blocked", "short travel"), ("relieved", "within tolerance")]:
        out = folder / case
        cad = json.loads((out / "diagnosis.json").read_bytes())["cad"]
        assert cad["state"] == expected
        assert not cad["observed_overlap_mm3"]
        if case == "blocked":
            assert cad["first_planned_overlap"]["travel_mm"] == pytest.approx(82)
        assert (out / "observed.step").stat().st_size > 1000
        assert (out / "annotated.mp4").stat().st_size > 1000


def test_motion_is_local_and_breaks_at_missing_observations():
    from mccad.video_events import local_motion

    records = [
        {"i": i, "spots": ([] if i == 3 else [{"track": 1, "point": [x, 1]}])}
        for i, x in enumerate([0, 2, 5, 7, 12, 18, 22, 27, 35, 36])
    ]
    result = local_motion(records, [0, 0, 34, 4], 10)
    assert (result["first_sample"], result["last_sample"]) == (4, 7)
    assert (result["net_px"], result["span_s"], result["coverage"]) == (15, 0.3, 0.4)
    assert local_motion(records, [35, 0, 39, 4], 10) is None

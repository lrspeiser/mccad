"""Non-robot fixtures. Measure real CAD first, then challenge the pattern rules."""

import asyncio
import json
import math
import os
import shutil
import sys
from importlib.util import find_spec

import cadquery as cq
import numpy as np
import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from mccad.http import app
from mccad.imports import install
from mccad.mechanism_geometry import body_features
from mccad.mechanism_patterns import recognize
from mccad.mechanisms import MechanismQuery, MechanismScan, mechanism_review

CFG = MechanismScan(source="1" * 64)


def band(i, p, diameter=10, length=80, external=True, axis=(0, 0, 1)):
    return {
        "instance": str(i),
        "center": list(p),
        "diameter_mm": diameter,
        "length_mm": length,
        "axis": list(axis),
        "external": external,
    }


def matches(bands, balls=(), cfg=CFG):
    return recognize(({"occurrences": len(bands) + len(balls)}, bands, balls), cfg)


def test_band_extractor():
    t = cq.Solid.makeCylinder(15, 70).cut(cq.Solid.makeCylinder(6, 70))
    faces, sphere = body_features(t)
    assert sphere is None
    assert sorted((f["external"], f["diameter_mm"]) for f in faces) == [(False, 12), (True, 30)]
    assert body_features(cq.Solid.makeCylinder(12, 80, angleDegrees=195)) == ([], None)
    assert body_features(cq.Solid.makeSphere(6, angleDegrees1=-90))[1]["diameter_mm"] == 12
    assert body_features(cq.Solid.makeSphere(6))[1] is None


def test_nested_stations_and_clearances():
    rods = [band(i, (0, i * 18, 0)) for i in range(4)]
    summary, rows = matches(rods)
    assert summary["supported_bank_ids"] == []
    assert rows[0]["measurements"]["gap_mm"] == pytest.approx([8, 8, 8])
    hardware = []
    for i in range(4):
        for side in (-1, 1):
            p = (0, 18 * i, side * 40)
            hardware.extend(
                [band(f"s{i}.{side}", p, 6, 12), band(f"h{i}.{side}", p, 6.05, 10, False)]
            )
    summary, groups = matches(rods + hardware)
    assert summary["supported_bank_ids"] == [0]
    assert groups[0]["matched_both_ends"] == 4
    assert summary["candidate_counts"]["shaft_in_bore"] == 8
    assert groups[-1]["measurements"]["diametral_clearance_mm"] == pytest.approx(0.05)
    assert matches(rods + hardware[:-2])[0]["supported_bank_ids"] == []


def test_reject_partial_and_false_interfaces():
    for p, d in [((0, 0, 100), 10), ((1, 0, 0), 10.1), ((0, 0, 0), 9.99), ((0, 0, 0), 11)]:
        assert matches([band("s", (0, 0, 0)), band("h", p, d, external=False)])[1] == []
    assert not matches([band(i, (15 * i, 0, 0), external=False) for i in range(4)])[1]
    assert not matches([band(i, (15 * i, 0, 0)) for i in (0, 1, 9, 10)])[1]
    assert not matches([band(i, (5 * i, 0, 0)) for i in range(3)])[1]
    assert not matches([band(i, (20 * i, 0, i * 100)) for i in range(3)])[1]
    assert not matches(
        [band(0, (0, 0, 0)), band(1, (15, 0, 0)), band(2, (30, 0, 0), axis=(0, 1, 0))]
    )[1]
    with pytest.raises(ValidationError):
        MechanismScan(source="2" * 64, speeds_m_s=[1])


def test_curved_path_and_pose_invariance():
    t = np.linspace(-0.7, 0.7, 6)
    x = np.column_stack((62 * np.cos(t), 62 * np.sin(t), 0 * t))
    rot, _ = np.linalg.qr(np.asarray([[1.0, 2, 3], [3, 1, -2], [-1, 0, 1]]))
    for r in [np.eye(3), rot]:
        rows = [band(i, r @ p + 7, axis=r[:, 2] * (-1) ** i) for i, p in enumerate(x)]
        summary, hits = matches(rows[::-1])
        assert summary["candidate_counts"] == {"parallel_path": 1}
        assert hits[0]["measurements"]["pitch_mm"] == pytest.approx([124 * math.sin(0.14)] * 5)
        assert summary["throughput_per_second"] is None and not summary["simulation_started"]


def test_stack_and_bearing_geometry():
    t = np.arange(12) * math.pi / 6
    balls = [
        {
            "instance": str(i + 4),
            "center": [20 * math.sin(u), 4, 20 * math.cos(u)],
            "diameter_mm": 4,
        }
        for i, u in enumerate(t)
    ]
    plates = [band(i, (0, 0, i * 10), length=3) for i in range(4)]
    summary, hits = matches(plates, balls)
    assert summary["candidate_counts"] == {"coaxial_stack": 1, "sphere_ring": 1}
    assert hits[1]["measurements"]["pitch_diameter_mm"] == pytest.approx(40)
    assert matches([], balls[:-1])[1] == []
    assert matches([], balls[:3])[1] == []


def fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_IMPORT_WORKERS", "2")
    a = cq.Assembly(name="untrusted_caption")
    for i in range(4):
        a.add(
            cq.Solid.makeCylinder(4, 90),
            name="untrusted_caption_" + str(i),
            loc=cq.Location((17 * i, 0, 0), (1, 0, 0), 32),
        )
    a.add(cq.Solid.makeBox(20, 20, 20), name="roller intake feeder", loc=cq.Location((180, 0, 0)))
    path = tmp_path / "shelf.step"
    a.export(str(path))
    return install(path)


def test_signed_study_http(tmp_path, monkeypatch):
    key = fixture(tmp_path, monkeypatch)
    monkeypatch.setenv("MCCAD_TOKEN", "study-test")
    with TestClient(app, headers={"Authorization": "Bearer study-test"}) as c:

        def post(path, **args):
            r = c.post("/v2/mechanisms/" + path, json=args)
            assert r.status_code == 200, r.text[:180]
            return r.json()

        result = post("recognize", source=key)
        h = result["handle"]
        assert result["summary"]["uses_labels"] is False
        page = post("review", handle=h, limit=1)
        assert page["matches"] == 1
        assert len(page["items"][0]["instances"]) == 4
        assert post("review", handle=h, offset=1)["items"] == []
        assert post("review", handle=h, kind="sphere_ring")["matches"] == 0
        assert "untrusted_caption" not in json.dumps(page)
        if shutil.which("ffmpeg") and shutil.which("ffprobe") and find_spec("cv2"):
            vid = post("video", handle=h, groups=[0])
            root = tmp_path / "v2" / vid["run"]
            assert (root / "mechanisms.mp4").stat().st_size > 1000
            assert b"untrusted_caption" not in (root / "assembly.glb").read_bytes()
            assert vid["summary"]["film"]["duration_s"] == pytest.approx(13)
        (tmp_path / "v2" / result["run"] / "mechanisms.json").write_text("[]")
        with pytest.raises(ValueError, match="changed"):
            mechanism_review(MechanismQuery(handle=h))


def test_name_free_mcp(tmp_path, monkeypatch):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    key = fixture(tmp_path, monkeypatch)

    async def exercise():
        ps = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.mcp"],
            env={**os.environ, "MCCAD_OUT": str(tmp_path)},
        )
        async with stdio_client(ps) as streams, ClientSession(*streams) as s:
            await s.initialize()
            result = await s.call_tool("mechanism_recognize", {"request": {"source": key}})
            assert not result.isError, result.content
            review = await s.call_tool(
                "mechanism_review", {"request": {"handle": result.structuredContent["handle"]}}
            )
            assert review.structuredContent["items"][0]["measurements"]["gap_mm"] == pytest.approx(
                [9, 9, 9]
            )

    asyncio.run(exercise())

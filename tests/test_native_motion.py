import asyncio
import hashlib
import json

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.native_mates import PROJECT
from examples.native_motion import replay
from mccad.http import app


def test_clear_endpoints_can_hide_a_nested_mate_collision(tmp_path, monkeypatch):
    trace = asyncio.run(replay(tmp_path))
    assert trace["start"]["can_commit"] and trace["static_end"]["can_commit"]
    blocked = trace["blocked"]["native_motion"]
    hit = blocked["witness"]
    assert hit["occurrences"] == ["arm", "stop"]
    assert hit["at_s"] == 1
    assert hit["coordinates"] == {"guard_hinge": {"angle": 45}, "sensor_slide": {"axial": 4.5}}
    assert hit["common_volume_mm3"] == pytest.approx(217.199128)
    assert trace["limited"]["native_motion"]["status"] == "unresolved"
    assert trace["limited"]["native_motion"]["certified_lower_gap_mm"] is None

    def verified(bundle, name):
        path = tmp_path / "v2" / bundle["run"] / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == bundle["sha256"][name]
        return path

    clear = trace["clear"]
    proof = json.loads(verified(clear, "motion.json").read_bytes())
    assert proof["pair_count"] == 5
    assert 0.25 <= proof["certified_lower_gap_mm"] <= proof["tightest_sample"]["distance_mm"]
    for pair in proof["pair_results"]:
        last = 0
        for interval in sorted(pair["certified_intervals"], key=lambda row: row["start_s"]):
            assert interval["start_s"] == last
            assert interval["lower_gap_mm"] >= pair["minimum_mm"]
            last = interval["end_s"]
        assert last == 2
    frames = json.loads(verified(clear, "motion-frames.json").read_bytes())["frames"]
    assert frames[0]["poses"]["head"]["origin"] == pytest.approx([36, 15, 11.5])
    assert frames[-1]["poses"]["head"]["origin"] == pytest.approx([12, 44, 11.5])
    witness = verified(trace["blocked"], "motion-witness.step")
    endpoint = verified(clear, "motion-end.step")
    for path in (witness, endpoint):
        solids = cq.importers.importStep(str(path)).solids().vals()
        assert len(solids) == 4 and all(solid.isValid() for solid in solids)

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "trial-token")
    case = {
        "project": PROJECT,
        "revision": clear["revision"],
        "times_s": [0, 0.3, 2],
        "tracks": [
            {"mate": "sensor_slide", "axis": "axial", "values": [2, 3.001, 7]},
            {"mate": "guard_hinge", "axis": "angle", "values": [0, 9, 90]},
        ],
        "pairs": [{"first": "head", "second": "arm", "minimum_mm": 0.25}],
    }

    async def http():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer trial-token"},
        ) as client:
            result = await client.post("/v2/motion/plan", json=case)
            assert result.status_code == 200
            assert result.json()["pair_scope"] == "named"
            adjusted = await client.post("/v2/motion/run", json=case)
            assert adjusted.status_code == 200
            assert adjusted.json()["native_motion"]["status"] == "clear"
            evidence = await client.post(
                "/v2/evidence/add",
                json={
                    "source": {"kind": "native", "project": PROJECT, "revision": clear["revision"]},
                    "title": "Checked native mate travel",
                    "record": {
                        "kind": "simulation",
                        "analysis": "motion",
                        "result": adjusted.json()["handle"],
                    },
                },
            )
            assert evidence.status_code == 200, evidence.text
            signed = evidence.json()
            assert signed["record"]["assessment"]["status"] == "passed"
            assert (
                signed["record"]["selector"]["case_sha256"]
                == adjusted.json()["sha256"]["motion-case.json"]
            )
            assert {"motion-frames.json", "motion-witness.step", "motion-end.step"} <= signed[
                "sha256"
            ].keys()
            frame_path = verified(adjusted.json(), "motion-frames.json")
            nonlinear = json.loads(frame_path.read_bytes())["frames"]
            assert nonlinear[1]["coordinates"]["sensor_slide"]["axial"] == pytest.approx(2.0625625)
            case["tracks"][1]["values"][-1] = 111
            refused = await client.post("/v2/motion/plan", json=case)
            assert refused.status_code == 422
            assert "Joint limit" in refused.text

    asyncio.run(http())

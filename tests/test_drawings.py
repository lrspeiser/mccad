import asyncio
import json

import cadquery as cq
import ezdxf
import pytest
from httpx import ASGITransport, AsyncClient

from examples.shop_drawing import run
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.http import app
from mccad.imports import install
from mccad.packages import sha


def test_drawing_mcp_round_trip_from_native_features(tmp_path):
    trace = asyncio.run(run(tmp_path))
    assert trace["conflict"]["sheets"][1]["spans_mm"]["z"] == pytest.approx(10)
    assert not trace["conflict"]["span_checks_passed"]
    assert trace["measured"]["sheets"][1]["spans_mm"] == pytest.approx({"x": 64, "y": 42, "z": 12})
    assert trace["measured"]["span_checks_passed"]
    result = trace["drawing"]
    assert result["drawings"]["pages"] == 4 and result["status"] == "drawing_review"
    root = tmp_path / "v2" / result["run"]
    report = json.loads((root / "drawing-report.json").read_text())
    for name in (
        "part-plate.step",
        "assembly.step",
        "section-2.dxf",
        "drawing.pdf",
        "drawing-report.json",
    ):
        assert sha(root / name) == result["sha256"][name]
    assert report["source"]["revision"] == result["revision"]
    assert [row["diameter_mm"] for row in report["sheets"][1]["openings"]] == pytest.approx(
        [11] * 4
    )
    assert len({tuple(row["center_mm"]) for row in report["sheets"][1]["openings"]}) == 4
    assert report["sheets"][1]["views"]["front"]["hidden"] > 0
    assert report["sheets"][1]["section"]["dxf_readback"]["entities"] > 4
    assert (root / "drawing.pdf").read_bytes().startswith(b"%PDF-")


def test_drawing_http_for_checked_step_and_moved_occurrence(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "draw-test")
    plate = cq.Workplane("XY").box(30, 18, 4).faces(">Z").workplane().hole(7)
    location = cq.Location((80, 20, 0), (0, 0, 1), 90)
    assembly = cq.Assembly(plate.val(), name="plate").add(plate.val(), name="turned", loc=location)
    source = tmp_path / "fixture.step"
    assembly.export(str(source))
    result = export_cad(ExportCAD(source=install(source)))
    ids = {row["names"][-1]: row["id"] for row in result["items"]}
    selected = ids["turned"]
    payload = {
        "source": {"kind": "exchange", "handle": result["handle"]},
        "sheets": [
            {"target": "assembly"},
            {"target": "part", "part": selected, "section": {"axis": "z", "at_mm": 0, "dxf": True}},
        ],
    }

    payload["sheets"][1]["opening_checks"] = [
        {
            "name": "origin",
            "x_mm": 0,
            "y_mm": 0,
            "diameter_mm": 7,
            "center_tolerance_mm": 0.01,
            "diameter_tolerance_mm": 0.05,
            "capture_radius_mm": 1,
        }
    ]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer draw-test"},
        ) as client:
            planned = await client.post("/v2/drawings/plan", json=payload)
            assert planned.status_code == 200, planned.text
            info = planned.json()
            assert info["opening_checks_passed"] is True
            assert info["sheets"][0]["spans_mm"]["x"] == pytest.approx(104)
            assert info["sheets"][1]["spans_mm"] == pytest.approx({"x": 30, "y": 18, "z": 4})
            assert info["sheets"][1]["openings"][0]["diameter_mm"] == pytest.approx(7)
            stale = await client.post(
                "/v2/drawings/generate", json=payload | {"planned_sha256": "0" * 64}
            )
            assert stale.status_code == 422 and "changed" in stale.text
            final = await client.post(
                "/v2/drawings/generate", json=payload | {"planned_sha256": info["plan_sha256"]}
            )
            assert final.status_code == 200, final.text
            bundle = tmp_path / "v2" / final.json()["run"]
            profile = ezdxf.readfile(bundle / "section-2.dxf")
            assert profile.units == ezdxf.units.MM
            assert [
                entity.dxf.radius for entity in profile.modelspace().query("CIRCLE")
            ] == pytest.approx([3.5])
            assert (bundle / "assembly.step").is_file()
            original_step = tmp_path / "v2" / result["handle"].split(".")[0] / "assembly.step"
            original_step.write_bytes(b"changed")
            damaged = await client.post("/v2/drawings/plan", json=payload)
            assert damaged.status_code == 422 and "digest changed" in damaged.text

    asyncio.run(exercise())

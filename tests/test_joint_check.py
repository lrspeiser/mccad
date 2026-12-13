import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient

from examples.bolt_joint import WIDER, case, run
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.http import app
from mccad.imports import install
from mccad.joint_case_worker import clamp_bounds, distribute
from mccad.joint_check import JointCase, JointLoad
from mccad.packages import sha


def test_bolt_joint_fit_loss_and_checked_step(tmp_path, monkeypatch):
    trace = asyncio.run(run(tmp_path))
    before, upgrade, end = (trace[key]["joint_check"] for key in ("before", "upgrade", "after"))
    incumbent = {(row["scenario"], row["load"]): row for row in before["case_summary"]}
    assert incumbent["intact", "eccentric_shear"]["status"] == "within_inputs"
    assert before["worst"]["mode"] == "joint_slip"
    assert before["worst"]["demand"] == upgrade["worst"]["demand"] == pytest.approx(1003.2403179)
    assert before["worst"]["capacity"] == 550
    assert upgrade["worst"]["capacity"] == 975
    assert end["worst"]["demand"] == pytest.approx(912.8610581)
    assert end["fit"]["grip_mm"] == pytest.approx(8)
    assert end["fit"]["passed"]
    for site in end["fit"]["sites"]:
        assert site["threads"]["engagement_mm"] == pytest.approx(4.1)
        assert site["head_seat_area_mm2"] > 0
        assert site["threads"]["seat_area_mm2"] > 0
        assert not site["head_tool_blockers"]
        for member in site["members"]:
            assert member["radial_gap_with_tolerance_mm"] == pytest.approx(0.13)
            assert member["ligament_mm"] == pytest.approx(6.25)
    manifest = trace["after"]
    bundle = tmp_path / "v2" / manifest["run"]
    report = json.loads((bundle / "joint-check.json").read_text())
    assert report["assembly_step_sha256"] == manifest["sha256"]["assembly.step"]
    assert sha(bundle / "joint-check.json") == manifest["sha256"]["joint-check.json"]
    assert report["hardware_qualified"] is False
    assert len(report["cases"]) == 12

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "joint-test")
    imported = export_cad(ExportCAD(source=install(bundle / "assembly.step")))
    names = {row["names"][-1].split(" ", 1)[0]: row["id"] for row in imported["items"]}
    payload = case(manifest["revision"], 5, WIDER)
    payload["source"] = {"kind": "exchange", "handle": imported["handle"]}
    for member in ("lower", "upper"):
        payload[member]["occurrence"] = names[member]
    for site in payload["sites"]:
        site["bolt"] = names[site["bolt"]]
        site["nut"] = names[site["nut"]]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer joint-test"},
        ) as client:
            reply = await client.post("/v2/analysis/joint", json=payload)
            assert reply.status_code == 200, reply.text
            assert reply.json()["joint_check"]["status"] == "within_inputs"
            payload["head_tool"]["radius_mm"] = 0.2
            reply = await client.post("/v2/analysis/joint", json=payload)
            assert reply.status_code == 200, reply.text
            mesh = reply.json()["joint_check"]
            assert mesh["status"] == "fit_failed"
            assert {issue["code"] for site in mesh["fit"]["sites"] for issue in site["issues"]} == {
                "HEAD_TOOL_ENVELOPE"
            }

    asyncio.run(exercise())


def test_equilibrium_requires_contact_when_tension_load_is_outside_the_bolt_group():
    anchors = [[-2, -1], [2, -1], [-2, 1], [2, 1]]
    load = JointLoad(id="center", at_mm=[0, 0, 0], force_n=[0, 0, 800])
    assert distribute(anchors, load)["precontact_axial_share_n"] == pytest.approx([200] * 4)
    assert distribute(anchors[:1], load)["status"] == "unrestrained_group"
    too_far = load.model_copy(update={"at_mm": [10, 0, 0]})
    assert distribute(anchors, too_far)["status"] == "compression_contact_required"
    tall_shear = JointLoad(id="elevated", at_mm=[0, 0, 10], force_n=[100, 0, 0])
    assert distribute(anchors, tall_shear)["status"] == "compression_contact_required"

    inputs = case("4" * 64, 4)
    inputs["friction"]["clamp"] = {
        "kind": "torque_estimate",
        "minimum_nm": 1,
        "maximum_nm": 1.5,
        "minimum_nut_factor": 0.12,
        "maximum_nut_factor": 0.20,
        "retained_min_fraction": 0.8,
        "basis": "synthetic torque interval",
    }
    assert clamp_bounds(JointCase.model_validate(inputs)) == pytest.approx((1000, 3125))

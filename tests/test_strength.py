"""Independent checks of equilibrium, demand, rejection and saved examples."""

import json
from hashlib import sha256
from math import hypot, pi
from pathlib import Path
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from mccad.fastener_loads import JointLimits, group, joint_report, point_checks
from mccad.strength import StandLoads
from mccad.synthesis import Synthesize, rank

RESULTS = Path("examples/strength/results")


def read(name):
    return json.loads((RESULTS / name).read_text())


def test_deck_rejects_shear_slip_and_overturning():
    task = Synthesize.model_validate(read("../../stand/studio.json")).requirement
    for extra, metric in [
        ({"max_deck_shear_mpa": 0.0001}, "deck_shear_mpa"),
        ({"push_n": 20, "min_static_friction": 0.01}, "required_static_friction"),
        ({"push_n": 20, "max_mean_bond_shear_mpa": 1e-6}, "mean_bond_shear_mpa"),
        ({"push_n": 300}, "overturning_nmm"),
    ]:
        candidates, summary = rank(task.model_copy(update={"loads": StandLoads(**extra)}))
        assert not candidates and summary["rejected_by"][metric] > 0
    stronger, _ = rank(task.model_copy(update={"loads": StandLoads(payload_factor=2)}))
    assert stronger[0].parameters["stock_mm"] == 22


def test_joint_equilibrium_and_missing_data():
    forces = group([[0, 0], [0, 72]], [136, 36], [0, -100])
    assert forces["peak_n"] == pytest.approx(hypot(50, 13600 / 72))
    assert group([[0, 0]], [136, 36], [0, -100])["status"] == "unrestrained_moment"
    assert group([[0, 0], [0, 72]], [0, 36], [0, -100])["peak_n"] == pytest.approx(50)
    with pytest.raises(ValidationError, match="retained clamp"):
        JointLimits(require_no_slip=True)
    with pytest.raises(ValidationError, match="net shear"):
        JointLimits(max_fastener_shear_mpa=20)
    with pytest.raises(ValidationError):
        JointLimits(effective_shear_area_mm2=5 * pi)
    task = Synthesize.model_validate(read("../../topology/robot.json")).requirement
    limits = JointLimits(
        min_slip_coefficient=0.2,
        min_retained_clamp_n=500,
        require_no_slip=True,
        effective_shear_area_mm2=8,
        max_fastener_shear_mpa=20,
    )
    spec = task.model_copy(update={"joint_limits": limits})
    assert all(not c.evidence()["passed"] for c in point_checks(spec, 3.175))
    with ZipFile(RESULTS / "original.zip") as z:
        fit = json.loads(z.read("fit.json"))
        plane = json.loads(z.read("plane.json"))
        report, checks = joint_report(spec, fit, plane)
        assert any(not c.evidence()["passed"] for c in checks)
        row = report["cases"][0]["joints"][0]
        assert row["net_shear_mpa"] == pytest.approx(forces["peak_n"] / 8)
        assert row["slip_screen"] == "exceeded"
        assert row["net_shear_mpa"] > row["gross_shank_shear_mpa"]


def test_strength_archive():
    result = read("comparison.json")
    for name in ("original", "bearing", "narrow", "loss-4", "nominal", "double"):
        path = RESULTS / (name + ".zip")
        assert sha256(path.read_bytes()).hexdigest() == result[name]["archive_sha256"]
        with ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            for member, h in manifest["sha256"].items():
                assert sha256(z.read(member)).hexdigest() == h
            if "stress" in manifest:
                report = json.loads(z.read("stress.json"))
                assert report["assembly_step_sha256"] == manifest["sha256"]["assembly.step"]
                assert not report["hardware_qualified"]
                for case in report["vertical_cases"]:
                    assert sum(case["beam_reactions_n"]) == pytest.approx(
                        case["payload_kg"] * 9.80665 + case["span_weight_n"]
                    )
            else:
                joints = json.loads(z.read("joints.json"))
                assert joints["plate_sha256"] == manifest["sha256"]["part-web.step"]
                assert not joints["hardware_qualified"]
                assert all(row["passed"] for row in joints["checks"])
                assert all(r["net_shear_mpa"] is None for r in joints["cases"][0]["joints"])
                for mesh in ("coarse", "fine"):
                    row = json.loads(z.read("plane.json"))[mesh]["cases"][0]
                    assert row["peak_max_shear_mpa"] >= row["peak_xy_shear_mpa"] > 0
                    total = -148 * 100
                    for a in row["anchors"]:
                        x, y = a["center_mm"]
                        fx, fy = a["reaction_n"]
                        total += x * fy - y * fx + a["local_moment_nmm"]
                    assert abs(total) < 1e-4
    assert result["nominal"]["stress"]["vertical_cases"][-1]["sag_mm"] > 0.6
    assert result["double"]["stress"]["vertical_cases"][-1]["sag_mm"] < 0.6
    assert result["narrow"]["peak_group_n"] > 2 * result["original"]["peak_group_n"]
    assert result["bearing"]["peak_bearing_mpa"] == pytest.approx(
        result["original"]["peak_bearing_mpa"] / 2
    )
    assert result["bearing"]["parameters"]["screw_mm"] == 14
    assert result["loss-2"]["status"] == result["loss-3"]["status"] == "no_screen_match"
    assert result["loss-4"]["peak_screen_n"] < 300


@pytest.mark.fea
def test_unconstrained_hole_rerun(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("gmsh")
    from mccad.plane import simulate

    with ZipFile(RESULTS / "loss-4.zip") as z:
        for name in ("load.json", "part-web.step"):
            (tmp_path / name).write_bytes(z.read(name))
        fit = json.loads(z.read("fit.json"))
    task = Synthesize.model_validate(
        {
            "project": "rerun",
            "requirement": json.loads((tmp_path / "load.json").read_text())["requirement"],
        }
    ).requirement
    analysis = simulate(tmp_path)
    assert len(analysis["missing_anchors"]) == 4
    peak = 0
    for i, case in enumerate(analysis["missing_anchors"]):
        for mesh in ("coarse", "fine"):
            assert case[mesh]["mesh_area_mm2"] == pytest.approx(analysis[mesh]["mesh_area_mm2"])
            row = case[mesh]["cases"][0]
            assert len(row["anchors"]) == 3
            assert task.anchors[i].xy not in [a["center_mm"] for a in row["anchors"]]
            assert row["motion_mm"] < task.max_motion_mm
            peak = max(peak, *(hypot(*a["reaction_n"]) for a in row["anchors"]))
    assert 274 < peak < 300
    data, checks = joint_report(task, fit, analysis)
    assert all(c.evidence()["passed"] for c in checks)
    assert max(r["screen_force_n"] for r in data["cases"][0]["joints"]) == pytest.approx(peak)
    task.joint_limits.max_fastener_force_n = 273
    assert all(c.evidence()["passed"] for c in point_checks(task, fit["thickness_mm"]))
    assert any(not c.evidence()["passed"] for c in joint_report(task, fit, analysis)[1])
    analysis["missing_anchors"].pop()
    with pytest.raises(ValueError, match="incomplete"):
        joint_report(task, fit, analysis)

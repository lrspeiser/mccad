import asyncio
import csv
import json

import pytest

from examples.engineering_inspection import inspection_plan, run
from mccad.drawings import DrawingSheet
from mccad.opening_checks import measure_pattern


def test_opening_limits_and_ambiguity():
    spec = inspection_plan()["sheets"][1]
    req = spec["opening_checks"][0]

    def inspect(*circles):
        return measure_pattern([req], list(circles))

    near = {"id": "C8", "center_mm": [9.06, 14.08, 12], "diameter_mm": 5.95}
    assert inspect(near)["passed"]
    assert not inspect(near | {"center_mm": [9.08, 14.08, 12]})["passed"]
    assert not inspect(near | {"diameter_mm": 6.051})["passed"]
    assert inspect()["checks"][0]["status"] == "missing"
    second = near | {"id": "C2", "center_mm": [12.5, 14, 12]}
    ambiguous = inspect(near, second)
    assert not ambiguous["passed"] and ambiguous["checks"][0]["status"] == "ambiguous"
    extra = inspect(near, second | {"center_mm": [70, 80, 12]})
    assert not extra["passed"] and extra["unmatched"] == ["C2"]
    assert measure_pattern([], [near]) is None
    with pytest.raises(ValueError, match="part sheet"):
        DrawingSheet(target="assembly", opening_checks=[req])
    with pytest.raises(ValueError, match="Separate"):
        DrawingSheet.model_validate(
            spec | {"opening_checks": [req, req | {"name": "other", "x_mm": 19}]}
        )
    with pytest.raises(ValueError, match="once"):
        DrawingSheet.model_validate(spec | {"opening_checks": [req, req | {"x_mm": 20}]})
    with pytest.raises(ValueError, match="Capture radius"):
        DrawingSheet.model_validate(spec | {"opening_checks": [req | {"capture_radius_mm": 0.05}]})


def test_mcp_uses_same_requirements_after_edit(tmp_path):
    asyncio.run(run(tmp_path))
    for stage in ("mismatch", "corrected"):
        path = tmp_path / stage
        with (path / "inspection-plan.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 11
        assert all(not r["measured_mm"] for r in rows)
        errors = {r["axis"] for r in rows if r["cad_within_tolerance"] == "False"}
        assert errors == (
            {"right_low.radial_error", "right_high.radial_error"} if stage == "mismatch" else set()
        )
        report = json.loads((path / "drawing-report.json").read_text())
        assert report["pages"] == 5
        checks = report["sheets"][1]["opening_inspection"]["checks"]
        assert checks[2]["x_mm"] == 91
        assert checks[2]["actual"]["center_mm"][0] == (88 if stage == "mismatch" else 91)


def test_exact_study_reopens_step_before_accepting_pattern(tmp_path):
    from examples.engineering_profile import tray
    from examples.engineering_search import pattern
    from mccad.native_grid import NativeGrid
    from mccad.profiles import ProfileCompose, profile_compose
    from mccad.synthesis import verify_trial

    axes = pattern()
    axes[0]["values_mm"] = [88, 91]
    axes[1]["values_mm"] = [14]
    spec = {
        "kind": "native_grid.v1",
        "templates": {"tray": profile_compose(ProfileCompose.model_validate(tray()))["source"]},
        "max_mass_g": 160,
        "axes": axes,
    }
    required = inspection_plan()["sheets"][1]["opening_checks"]
    with pytest.raises(ValueError, match="requires a part"):
        NativeGrid(**spec, opening_checks={"missing": required})
    task = NativeGrid(**spec, opening_checks={"plate": required}, cutter_diameters_mm={"plate": 5})
    for case, trial in enumerate(task.candidates()):
        root = tmp_path / trial.id
        root.mkdir()
        attempt, *_ = verify_trial(task, trial, root)
        assert attempt["failed"] == (["opening_failures.plate"] if case == 0 else [])
        report = json.loads((root / "opening-inspection.json").read_text())["plate"]
        assert report["passed"] == (case == 1)
        assert json.loads((root / "cutter-access.json").read_text())["plate"]["passed"]


def test_top_cutter_reach_round_sharp_and_undersized():
    import math

    import cadquery as cq

    from mccad.cutter_access import cutter_check

    plain = cq.Workplane("XY").box(40, 30, 8)
    assert not cutter_check(plain.val(), 5)["passed"]
    hole = plain.faces(">Z").workplane().hole(4)
    assert not cutter_check(hole.val(), 5)["passed"]
    assert cutter_check(hole.val(), 4)["passed"]
    pocket = cq.Workplane("XY").box(22, 14, 12)
    block = cq.Workplane("XY").box(40, 30, 8)
    clear = cutter_check(block.cut(pocket.edges("|Z").fillet(4)).val(), 5)
    assert clear["passed"]
    sharp = cutter_check(block.cut(pocket).val(), 5)
    assert not sharp["passed"]
    assert sharp["openings"][0]["residual_mm2"] == pytest.approx((4 - math.pi) * 2.5**2)
    assert len(sharp["openings"][0]["regions"]) == 4

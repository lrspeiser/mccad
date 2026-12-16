"""Run accepted and rejected designs against an isolated, real MCP process."""

import asyncio
import json

import pytest

from examples import branched_wiring, indexed_fixture, retained_checks
from mccad.cam_sequence import CamSequence
from mccad.design_checks import DesignChecks, promote


def test_constraints_only_strengthen_across_studies():
    checks = DesignChecks(
        max_mass_g=15,
        gaps=[{"first": "a", "second": "b", "minimum_mm": 3}],
        cutter_diameters_mm={"plate": 5},
    )
    grid = DesignChecks(max_mass_g=20, gaps=[{"first": "b", "second": "a", "minimum_mm": 4}])
    result = promote(grid, checks)
    assert result.max_mass_g == 15
    assert len(result.gaps) == 1 and result.gaps[0].minimum_mm == 4
    assert result.cutter_diameters_mm == {"plate": 5}
    with pytest.raises(ValueError, match="project_configure"):
        promote(DesignChecks(max_mass_g=12, cutter_diameters_mm={"plate": 3}), result)


def test_reject_mixed_part_sequence():
    spec = indexed_fixture.sequence("a" * 64, "correct")
    spec["setups"][1]["part"] = "new_part"
    with pytest.raises(ValueError, match="same source"):
        CamSequence.model_validate(spec)


def test_retained_checks_across_clone_and_rebuild(tmp_path):
    asyncio.run(retained_checks.run(tmp_path))
    assert (tmp_path / "tray.mccad").stat().st_size


def test_assembly_wiring_and_travel(tmp_path):
    asyncio.run(branched_wiring.run(tmp_path))
    report = json.loads((tmp_path / "crossing/wiring.json").read_text())
    assert report["travel"]["witness"]["at"] == 15
    assert (tmp_path / "crossing/travel-witness.step").is_file()
    assert len((tmp_path / "routed/wire-cut.csv").read_text().splitlines()) == 7


def test_indexed_stock_replay_and_packet(tmp_path):
    asyncio.run(indexed_fixture.run(tmp_path))
    assert (tmp_path / "correct/finished.step").is_file()
    assert not (tmp_path / "clamp/finished.step").exists()


def test_recheck_replays_old_paths_and_retains_signed_history(tmp_path, monkeypatch):
    from examples.changed_machining import run
    from mccad.recheck import Recheck
    from mccad.review_history import ReviewHistory, review_history

    result = asyncio.run(run(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    key = {"project": indexed_fixture.PROJECT, "revision": result["revision"]}
    request = ReviewHistory(**key, limit=2)
    page = review_history(request)
    assert len(page["reviews"]) == 2 and page["next_before"]
    second = review_history(ReviewHistory(**key, before=page["next_before"]))
    assert len(second["reviews"]) == 2
    rows = page["reviews"] + second["reviews"]
    assert {r["machining"] for r in rows if r["kind"] == "cam_sequence"} == {"passed", "blocked"}
    assert {r["evidence"]["manufacturing"] for r in rows if r["kind"] == "revision_review"} == {
        "passed",
        "blocked",
    }
    assert not review_history(ReviewHistory(**key, branch="unrelated"))["reviews"]
    with pytest.raises(ValueError, match="Machining plan must reference"):
        Recheck(**key, machining=indexed_fixture.sequence("a" * 64, "correct"))
    # No re-signing of a modified review found in the local ledger.
    path = tmp_path / "workspace" / "v2" / result["run"] / "manifest.json"
    path.write_bytes(path.read_bytes() + b" ")
    missing = review_history(ReviewHistory(**key))
    assert missing["unavailable"] == 1 and len(missing["reviews"]) == 3


def test_runout_carries_between_setups_and_frame_error_stops(tmp_path):
    import math

    import cadquery as cq

    from mccad.indexed_geometry import sequence

    workpiece = cq.Solid.makeBox(80, 50, 10, pnt=(0, 0, -10))
    for origin, depth in [((18, 15, -4), 5), ((60, 15, -11), 4)]:
        workpiece = workpiece.cut(cq.Solid.makeCylinder(3, depth, pnt=origin))
    cq.exporters.export(workpiece, str(tmp_path / "part-base.step"))
    for mode in ["correct", "wrong_frame"]:
        stages = tmp_path / mode
        stages.mkdir()
        spec = indexed_fixture.sequence("b" * 64, mode)
        spec["setups"][0]["tool"]["runout_mm"] = 0.01
        spec["setups"][0]["max_gouge_mm3"] = 1
        sequence(stages, tmp_path, CamSequence.model_validate(spec))
        result = json.loads((stages / "cam-sequence.json").read_text())
        assert result["status"] == "blocked" and not (stages / "finished.step").exists()
        if mode == "wrong_frame":
            assert (
                len(result["stations"]) == 1
                and result["issues"][0]["code"] == "STOCK_FRAME_MISMATCH"
            )
        else:
            last = result["stations"][1]
            assert last["runout_mm"] == 0
            assert last["uncut_upper_mm3"] == pytest.approx(
                4 * math.pi * (3**2 - 2.99**2), abs=1e-5
            )
            assert last["gouge_upper_mm3"] == pytest.approx(
                4 * math.pi * (3.01**2 - 3**2), abs=1e-5
            )


def test_moving_connectors_and_wrong_pin_assignments():
    from mccad.wiring_spec import WiringPlan

    plan = branched_wiring.wiring("routed")
    plan["travel"]["moving"] = ["hub"]
    with pytest.raises(ValueError, match="stationary"):
        WiringPlan.model_validate(plan)
    plan = branched_wiring.wiring("routed")
    plan["branches"]["trunk"]["end"] = plan["branches"]["sensor"]["end"]
    with pytest.raises(ValueError, match="exactly once"):
        WiringPlan.model_validate(plan)

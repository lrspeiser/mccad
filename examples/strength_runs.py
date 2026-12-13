"""Agent example. Rerun geometry, hardware selection and static checks under changed requirements."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.installed_runs import fixture
from mccad.api import outputs
from mccad.packages import save
from mccad.synthesis import Synthesize, synthesize

BASE = Path(__file__).parent / "strength"


def load(name):
    return json.loads((BASE / name).read_text())


def build(name, raw, settings, dest):
    request = Synthesize.model_validate(
        {
            "project": "strength-" + name,
            "requirement": raw["requirement"] | settings,
            "parallel_trials": 1,
        }
    )
    report = synthesize(request)
    result = {
        "status": report["outcome"],
        "screen_passed": report["screen"]["screen_passed"],
        "rejected_by": report["screen"]["rejected_by"],
    }
    if report["bundle"] is None:
        print(name, result, flush=True)
        return result
    trial = next(a for a in report["attempts"] if a["id"] == report["selected"])
    pkg = report["bundle"]
    root = outputs() / "v2" / pkg["run"]
    result.update(
        archive_sha256=fixture(dest, root, name),
        revision=pkg["revision"],
        mass_g=pkg["mass_g"],
        parameters=trial["parameters"],
    )
    if "stress" in pkg:
        result.update(stress=pkg["stress"])
    else:
        case = pkg["joints"]["cases"][0]
        result.update(
            peak_group_n=case["group"]["peak_n"],
            peak_rigid_hole_n=max(
                r["force_estimates_n"]["fine"] for r in case["joints"] if r["role"] == "anchor"
            ),
            peak_screen_n=max(r["screen_force_n"] for r in case["joints"]),
            peak_bearing_mpa=max(r["plate_bearing_mpa"] for r in case["joints"]),
            gross_shank_shear_mpa=max(r["gross_shank_shear_mpa"] for r in case["joints"]),
            lost_anchor=case["one_anchor_removed"],
            plate=pkg["topology"]["cases"][0],
        )
    print(name, result["mass_g"], result.get("peak_screen_n"), flush=True)
    return result


def run(dest):
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, patch.dict(os.environ, MCCAD_OUT=tmp):
        comparisons = load("cases.json")
        result = {"scope": comparisons["scope"]}
        for name, loads in comparisons["stand"].items():
            result[name] = build(name, load("../stand/studio.json"), {"loads": loads}, dest)

        def bracket(name, positions, limits):
            settings = {
                "anchors": [{"x_mm": 12, "y_mm": p} for p in positions],
                "joint_limits": limits,
            }
            return build(name, load("../topology/robot.json"), settings, dest)

        for name, case in comparisons["robot"].items():
            result[name] = bracket(name, case["y_mm"], case["limits"])
        loss = comparisons["survive_one_missing_anchor"]
        for positions in loss["allowable_y_patterns_mm"]:
            name = "loss-" + str(len(positions))
            result[name] = bracket(name, positions, loss["limits"])
            if result[name]["status"] == "selected":
                result["loss_selection"] = name
                break
        save(dest, "comparison.json", result)
        assert result["loss_selection"] == "loss-4"
        assert (
            result["bearing"]["parameters"]["thickness_mm"]
            > result["original"]["parameters"]["thickness_mm"]
        )
        assert (
            result["nominal"]["parameters"]["stock_mm"] < result["double"]["parameters"]["stock_mm"]
        )


if __name__ == "__main__":
    run(BASE / "results")

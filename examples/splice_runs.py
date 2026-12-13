"""Reproduce the panel designs and four simulated gauge outcomes with a temporary ledger."""

import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.installed_runs import fixture
from mccad.api import outputs
from mccad.inspection import Inspect, inspect
from mccad.packages import save
from mccad.synthesis import Synthesize, synthesize

BASE = Path(__file__).parent / "splice"


def gauge(root, handle):
    plan = json.loads((root / "inspection.json").read_text())
    data = {k: {"mm": v, "uncertainty_mm": 0.001} for k, v in plan["dimensions"].items()}
    result = {}
    for case, shift in (("nominal", 0), ("shifted", 0.08), ("borderline", 0.01), ("missing", 0)):
        values = data.copy()
        values["lower_0_x"] = {
            "mm": round(data["lower_0_x"]["mm"] + shift, 6),
            "uncertainty_mm": 0.001,
        }
        if case == "missing":
            del values["upper_1_t"]
        report = inspect(Inspect(handle=handle, basis="simulated", sample=case, readings=values))
        result[case] = {"shift_x_mm": shift, **report}
    assert [r["status"] for r in result.values()] == [
        "within_limits",
        "outside_limits",
        "uncertain",
        "incomplete",
    ]
    return result


def run(dest):
    dest.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp, patch.dict(os.environ, MCCAD_OUT=tmp):
        result = {}
        previous = None
        for name, loss, ratio in (
            ("pair", False, 2.5),
            ("redundant", True, 2.5),
            ("robot", True, 3.3),
            ("duct", False, 2.75),
        ):
            example = "duct" if name == "duct" else "robot"
            raw = json.loads((BASE / f"{example}.json").read_text())
            raw["requirement"].update(check_rivet_loss=loss, min_strength_ratio=ratio)
            if name != "duct":
                raw["base"] = previous
            decision = synthesize(Synthesize.model_validate(raw))
            if decision["outcome"] != "selected":
                raise ValueError([a["failed"] for a in decision["attempts"]])
            bundle = decision["bundle"]
            previous = bundle["revision"]
            root = outputs() / "v2" / bundle["run"]
            selected = next(a for a in decision["attempts"] if a["id"] == decision["selected"])
            elastic = json.loads((root / "elastic.json").read_text())
            row = {
                "revision": previous,
                "parent": raw.get("base"),
                "screened": decision["screen"]["evaluated"],
                "screen_passed": decision["screen"]["screen_passed"],
                "strength_target": ratio,
                "check_rivet_loss": loss,
                "selected": selected["id"],
                "design": selected["parameters"],
                "mass_g": bundle["mass_g"],
                "ratio": bundle["splice"]["catalog_strength_ratio"],
                "checks": {
                    k: elastic[k]
                    for k in (
                        "peak_pin_n",
                        "worst_case",
                        "peak_vm_mpa",
                        "max_motion_mm",
                        "motion_change",
                        "peak_change",
                    )
                },
                "attempts": [
                    {
                        "id": a["id"],
                        "failed": a["failed"],
                        "ratio": a["splice"]["catalog_strength_ratio"],
                        "rivet": a["parameters"]["rivet"],
                        "count": a["parameters"]["count"],
                        "overlap_mm": a["parameters"]["overlap_mm"],
                        "fea_peak_n": a["splice"]["fea_peak_n"],
                    }
                    for a in decision["attempts"]
                ],
                "archive_sha256": fixture(dest, root, name),
            }
            for f in ("layout.svg", "drill.csv"):
                copyfile(root / f, dest / (name + "-" + f))
            if name == "robot":
                assert decision["attempts"][0]["id"] == result["redundant"]["selected"]
                assert decision["attempts"][0]["failed"] == ["strength_ratio"]
                save(dest, "inspection-simulated.json", gauge(root, bundle["handle"]))
            print(name, row["screen_passed"], row["mass_g"], row["attempts"], flush=True)
            result[name] = row
        raw["base"] = previous
        raw["requirement"]["blind_space_mm"] = 7
        blocked = synthesize(Synthesize.model_validate(raw))
        assert blocked["outcome"] == "no_screen_match" and not blocked["bundle"]
        result["duct_7mm"] = {"status": blocked["outcome"], "screen": blocked["screen"]}
        save(dest, "comparison.json", result)


if __name__ == "__main__":
    run(BASE / "results")

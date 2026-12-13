"""Recreate the four-to-six bolt redesign and an independent lab equipment example."""

import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.installed_runs import fixture
from mccad.packages import save
from mccad.synthesis import Synthesize, synthesize

BASE = Path(__file__).parent / "service"


def summarize(attempt):
    p = attempt["parameters"]
    s = attempt["service"]
    return {
        "id": attempt["id"],
        "stock": s["stock"],
        "rail_bolts": p.get("rail_bolts", 0),
        "mass_g": s["mass_g"],
        "failed": attempt["failed"],
        "peaks": {v["metric"]: v["actual"] for v in s["checks"]},
        "cases_per_mesh": s["cases_per_mesh"],
        "governing": s["governing"],
    }


def example(name, data, tmp, dest):
    raw = json.loads((BASE / ("lab.json" if name == "lab" else "robot.json")).read_text())
    if name == "clamp":
        raw["project"] = "reduced-frame-clamp"
        raw["service"]["limits"]["frame"]["min_clamp_n"] = 10
    if name == "four":
        raw["requirement"]["rail_options"] = [2]
        raw["service"].update(max_panel_bend_mm=0.35, max_device_motion_mm=0.18)
        raw["parallel_trials"] = 1
    if name == "robot":
        raw["base"] = data["four"]["revision"]
    result = synthesize(Synthesize.model_validate(raw))
    print(name, result["outcome"], [summarize(a) for a in result["attempts"]], flush=True)
    if result["outcome"] != "selected":
        raise ValueError(name + " no passing candidate")
    bundle = result["bundle"]
    root = Path(tmp) / "v2" / bundle["run"]
    row = {
        "revision": bundle["revision"],
        "parent": raw.get("base"),
        "evaluated": result["screen"]["evaluated"],
        "preliminary": result["screen"]["screen_passed"],
        "selected": result["selected"],
        "solids": bundle["solids"],
        "listed_batch_usd_cents": bundle.get("installation", {}).get("listed_usd_cents"),
        "trials": [summarize(a) for a in result["attempts"]],
        "archive_sha256": fixture(dest, root, name),
    }
    for file in ("failure-modes.csv", "joint-loads.csv", "layout.svg"):
        copyfile(root / file, dest / (name + "-" + file))
    data[name] = row


def run(dest):
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, patch.dict(os.environ, MCCAD_OUT=tmp):
        data = {}
        for name in ("four", "robot", "lab", "clamp"):
            example(name, data, tmp, dest)
        assert data["four"]["selected"] == data["robot"]["trials"][0]["id"]
        assert data["robot"]["trials"][0]["failed"] == ["panel_bend_mm", "device_motion_mm"]
        assert data["robot"]["selected"] == data["robot"]["trials"][1]["id"]
        assert data["lab"]["selected"] == data["lab"]["trials"][1]["id"]
        assert data["clamp"]["selected"] == data["robot"]["trials"][2]["id"]
        assert data["clamp"]["trials"][1]["failed"] == ["frame.slip_fraction"]
        save(dest, "comparison.json", data)


if __name__ == "__main__":
    run(BASE / "results")

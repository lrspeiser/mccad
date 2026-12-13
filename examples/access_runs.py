"""Run independent functional briefs, then analyze travel on existing and custom CAD."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from examples.installed_runs import fixture
from mccad.api import outputs
from mccad.packages import save
from mccad.revisions import Write, commit
from mccad.synthesis import Synthesize, synthesize
from mccad.travel import Travel, analyze

BASE = Path(__file__).parent / "access"


def request(name):
    return json.loads((BASE / f"{name}.json").read_text())


def run_cover(name, dest):
    brief = request(name)
    if name == "lab":
        control = synthesize(
            Synthesize.model_validate(
                brief
                | {"requirement": brief["requirement"] | {"keepouts": []}, "parallel_trials": 1}
            )
        )
        brief["base"] = control["bundle"]["revision"]
    result = synthesize(Synthesize.model_validate(brief))
    assert result["outcome"] == "selected", result["attempts"]
    bundle = result["bundle"]
    root = outputs() / "v2" / bundle["run"]
    info = json.loads((root / "motion.json").read_text())
    failed = [a for a in result["attempts"] if a["failed"]]
    if name == "lab":
        assert failed[0]["id"] == control["selected"]
        assert failed[0]["motion"]["blocked"]["sample_rack"]["actual_overlap_mm3"] > 0
        assert control["bundle"]["motion"]["travel_deg"] == 90 and info["travel_deg"] == -90
    print(name, bundle["mass_g"], info["travel_deg"], info["access_gap_mm"], flush=True)
    return {
        "evaluated": result["screen"]["evaluated"],
        "screen_passed": result["screen"]["screen_passed"],
        "control_revision": brief.get("base"),
        "revision": bundle["revision"],
        "turn_deg": info["travel_deg"],
        "pivot_mm": info["pivot_mm"],
        "failed": [{"id": a["id"], "blocked": a["motion"]["blocked"]} for a in failed],
        "mass_g": bundle["mass_g"],
        "listed_usd_cents": bundle["motion"]["listed_usd_cents"],
        "access_gap_mm": info["access_gap_mm"],
        "ideal_peak_nm": info["dynamics"]["ideal_peak_abs"],
        "archive_sha256": fixture(dest, root, name),
    }


def run_slide(dest):
    job = request("slide")
    write = Write.model_validate(job["write"])
    revision = commit(write)["revision"]
    bundle = analyze(Travel(project=write.project, revision=revision, motion=job["motion"]))
    root = outputs() / "v2" / bundle["run"]
    result = json.loads((root / "motion.json").read_text())
    assert not any(r["interferences"] for r in result["poses"])
    assert result["status"] == "blocked" and result["witness"]["overlap_mm3"] > 0
    print("slide", result["witness"], flush=True)
    return {"witness": result["witness"], "archive_sha256": fixture(dest, root, "slide")}


def laptop(offset, spec):
    """Use the winning stand's feature graph and the dimensions from the upright study.
    World axes are X across the desk and Y away from the user. The lid starts flat.
    """
    with ZipFile(BASE.parent / "stand" / "results" / "winner.zip") as z:
        source = json.loads(z.read("source.json"))
    graph = source["graph"]
    graph["frames"] = {"hinge": {"origin": [330, -offset, 16.8]}}

    def add(key, w, d, h, y, z, mobile=False):
        graph["features"][key] = {"op": "box", "size": [w, d, h], "origin": [-w / 2, y, z]}
        # Moving envelope normalized to one kg total. Static proxy masses are placeholders.
        graph["parts"][key] = {"body": key, "density_kg_m3": rho if mobile else 1000}
        graph["occurrences"][key] = (
            {"part": key, "origin": [0, 0, 0], "frame": "hinge"}
            if mobile
            else {"part": key, "origin": [330, 0, 0]}
        )

    rho = 1e9 / (355.7 * 248.1 * 5 + 341 * 226)
    add("foot", 245, 168, 6, 16, 170)
    add("post", 106, 18, 206, 111, 176)
    add("neck", 92, 44, 48, 67, 334)
    add("display", 623, 30, 362, 37, 286)
    add("glass", 595, 1, 334, 36, 300)
    add("lid", 355.7, 248.1, 5, -248.1, -5, True)
    add("screen", 341, 226, 1, -237.2, -6, True)
    return source, {
        "frame": "hinge",
        "duration_s": spec["duration_s"],
        "clearance_mm": spec["clearance_mm"],
        "joint": {
            "kind": "hinge",
            "pivot_mm": [330, -offset, 16.8],
            "axis": [-1, 0, 0],
            "travel_deg": spec["travel_deg"],
        },
    }


def run_laptop(dest):
    spec = request("laptop")
    rows = []
    project = "studio-lid"
    base = None
    for offset in range(spec["start_offset_mm"], spec["max_offset_mm"] + 1, spec["step_mm"]):
        source, motion = laptop(offset, spec)
        base = commit(Write(project=project, key=f"trial-{offset}", base=base, source=source))[
            "revision"
        ]
        bundle = analyze(Travel(project=project, revision=base, motion=motion))
        root = outputs() / "v2" / bundle["run"]
        report = json.loads((root / "motion.json").read_text())
        row = {
            "offset_mm": offset,
            "revision": base,
            "status": report["status"],
            "witness": report["witness"],
            "query_count": report["query_count"],
        }
        if report["status"] == "clear":
            row["lower_bound_mm"] = min(
                i["gap_bound_mm"] for p in report["pairs"] for i in p["intervals"]
            )
            row["end_gap_mm"] = min(p["end_mm"] for p in report["pairs"])
        if not rows or row["status"] == "clear":
            row["archive_sha256"] = fixture(dest, root, f"laptop-{offset}")
        print("laptop", offset, row["status"], row["witness"], flush=True)
        rows.append(row)
        if row["status"] == "clear":
            break
    assert rows[-1]["status"] == "clear" and rows[0]["status"] == "blocked"
    return {
        "brief": spec,
        "trials": rows,
        "scope": "Illustrative lid and display envelopes. Hinge arc and thickness assumed. Base omitted. Moving mass normalized to 1 kg. No Apple hinge data or physical test.",
    }


def run(dest):
    dest.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as temp, patch.dict(os.environ, MCCAD_OUT=temp):
        result = {name: run_cover(name, dest) for name in ["lab", "robot"]}
        result.update(slide=run_slide(dest), laptop=run_laptop(dest))
        save(dest, "comparison.json", result)


if __name__ == "__main__":
    run(BASE / "results")

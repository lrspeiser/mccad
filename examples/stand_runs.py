"""A small agent client. Build the unconstrained winner plus two style/material alternatives."""

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.installed_runs import fixture
from mccad.api import worker
from mccad.packages import save
from mccad.revisions import prepare
from mccad.stand import STYLES, WOODS
from mccad.synthesis import Synthesize, rank, synthesize

BASE = Path(__file__).parent / "stand"


def run(name, request, dest):
    result = synthesize(request)
    if result["outcome"] != "selected":
        raise RuntimeError(result["outcome"])
    bundle = result["bundle"]
    root = Path(os.environ["MCCAD_OUT"]) / "v2" / bundle["run"]
    hash_value = fixture(dest, root, name)
    shutil.copyfile(root / "assembly.step", dest / f"{name}.step")
    trial = result["attempts"][0]
    print(name, trial["parameters"], bundle["fit"]["loaded_gap_mm"], flush=True)
    return {
        "archive_sha256": hash_value,
        "design": trial["parameters"],
        "mass_g": bundle["mass_g"],
        "interference_count": bundle["interference_count"],
        "fit": bundle["fit"],
    }


def rebuild(dest):
    dest.mkdir(parents=True, exist_ok=True)
    job = Synthesize.model_validate_json((BASE / "studio.json").read_bytes())
    choices, screen = rank(job.requirement)
    rows = []
    for wood in WOODS:
        for style in STYLES:
            match = next(
                t
                for t in choices
                if t.parameters["wood"] == wood and t.parameters["style"] == style
            )
            rows.append({**match.parameters, "mass_g": match.score[1], "sag_mm": match.score[2]})
    jobs = {"winner": job}
    for style, wood in [("panel", "maple"), ("round", "ash")]:
        task = job.requirement.model_copy(update={"style": style, "wood": wood})
        jobs[style] = job.model_copy(update={"requirement": task, "project": "studio-" + style})
    with TemporaryDirectory() as tmp, patch.dict(os.environ, MCCAD_OUT=tmp):
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {key: pool.submit(run, key, task, dest) for key, task in jobs.items()}
            built = {key: v.result() for key, v in futures.items()}
        if built["winner"]["design"] != choices[0].parameters:
            raise ValueError("selected a different trial")
        winner = built["winner"]["design"]
        # Rebuild the actual 140 mm rejected candidate for the front-view comparison.
        keys = ("stock_mm", "width_mm", "depth_mm", "wood", "style")
        low = next(
            t
            for t in job.requirement.candidates()
            if t.parameters["lift_mm"] == 140 and all(t.parameters[k] == winner[k] for k in keys)
        )
        failures = [c.evidence() for c in low.checks if not c.evidence()["passed"]]
        assert [e["metric"] for e in failures] == ["loaded_gap_mm"]
        source, plan = prepare(job.requirement.source(low))
        rejected = Path(tmp) / "rejected"
        rejected.mkdir()
        save(rejected, "source.json", source.model_dump())
        save(rejected, "plan.json", plan)
        worker("solids", rejected)
        shutil.copyfile(rejected / "assembly.step", dest / "rejected-140mm.step")
        save(
            dest,
            "comparison.json",
            {
                "screen": screen,
                "best_by_style_and_wood": rows,
                "exports": built,
                "rejected": {
                    "design": low.parameters,
                    "failed": failures,
                    "nominal_gap_mm": 140
                    + job.requirement.housing_bottom_mm
                    - job.requirement.laptop_top_mm,
                },
            },
        )


if __name__ == "__main__":
    import sys

    rebuild(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/stand-demo"))

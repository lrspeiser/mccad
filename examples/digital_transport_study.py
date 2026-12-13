"""Run development trials with independent timestep and proxy refinements."""

import argparse
import json
from collections import Counter
from itertools import product
from pathlib import Path

from mccad.packages import save
from mccad.transport_contact import TransportTrial, simulate, stability

SOLVERS = ((0.001, 16), (0.0005, 16), (0.0005, 48))
SEEDS = (971, 1301, 1531)


def run(tree, output):
    cases = [
        TransportTrial(design=design, load=load, scenario=scenario, seed=seed)
        for design, load, scenario, seed in product(
            ("stock", "cassette"), ("pair", "crowded"), ("nominal", "reverse", "rim_stop"), SEEDS
        )
    ]
    cases.extend(TransportTrial(design="cassette", load="tray", seed=seed) for seed in SEEDS)
    reports = []
    for trial in cases:
        runs = []
        for dt, facets in SOLVERS:
            result, xml = simulate(tree, trial, timestep=dt, facets=facets, record=True)
            case = output / result["case_sha256"] / f"{dt:g}-{facets}"
            case.mkdir(parents=True, exist_ok=True)
            save(case, "trace.json", result)
            (case / "model.xml").write_text(xml)
            runs.append(result)
        time = stability(runs[0], runs[1])
        mesh = stability(runs[1], runs[2])
        joint = stability(runs[0], runs[2])
        reports.append(
            {
                "trial": trial.model_dump(mode="json"),
                "case_sha256": runs[0]["case_sha256"],
                "timestep": time,
                "facets": mesh,
                "combined": joint,
                "runs": [
                    {
                        k: row[k]
                        for k in (
                            "model_sha256",
                            "timestep_s",
                            "roller_facets",
                            "final",
                            "worst_contact",
                            "max_solver_overlap_mm",
                        )
                    }
                    for row in runs
                ],
            }
        )
        print(
            trial.design,
            trial.load,
            trial.scenario,
            trial.seed,
            time["within_tolerance"],
            mesh["within_tolerance"],
            joint["within_tolerance"],
            flush=True,
        )
    accepted = [
        row
        for row in reports
        if all(row[key]["within_tolerance"] for key in ("timestep", "facets", "combined"))
    ]
    failures = [
        row for row in accepted if any(value["event"] == "jam" for value in row["runs"][0]["final"])
    ]
    representative = max(
        failures, default=None, key=lambda row: row["runs"][0]["max_solver_overlap_mm"]
    )
    summary = {
        "source": tree["source"],
        "scope": "Development seeds only. Outcomes are from an uncalibrated geometry-linked model.",
        "solver": runs[0]["solver"],
        "cases": len(reports),
        "runs": len(reports) * len(SOLVERS),
        "timestep_pass": sum(r["timestep"]["within_tolerance"] for r in reports),
        "facets_pass": sum(r["facets"]["within_tolerance"] for r in reports),
        "all_checks_pass": len(accepted),
        "terminal_counts_fine": {
            design: dict(
                Counter(
                    event["event"]
                    for row in reports
                    if row["trial"]["design"] == design
                    for event in row["runs"][-1]["final"]
                )
            )
            for design in ("stock", "cassette")
        },
        "replay_case": representative["trial"] if representative else None,
        "replay_id": representative["case_sha256"] if representative else None,
        "trials": reports,
    }
    save(output, "study.json", summary)
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for name in ("tree", "raw", "report"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    summary = run(json.loads(args.tree.read_text()), args.raw)
    save(args.report.parent, args.report.name, summary)

"""Run the digital checks from a frozen protocol without implying calibration."""

import argparse
import itertools
import json
from pathlib import Path

from mccad.feed_screen import simulate
from mccad.mixtape_pin import SOURCE
from mccad.packages import save, sha
from mccad.qualification import compare_runs
from mccad.tray_calibration import Trial, converged, run_trial


def tray(root, protocol):
    grid = []
    for seed, mu, roll, stop in itertools.product(
        protocol["development_seeds"][:3], (0.25, 0.55, 0.85), (0.0005, 0.004, 0.010), (False, True)
    ):
        trial = Trial(seed, mu, roll, stop)
        coarse, _ = run_trial(trial)
        fine, _ = run_trial(trial, timestep=0.0005)
        grid.append({"coarse": coarse, "fine": fine, "comparison": converged(coarse, fine)})

    def rank(row):
        r = row["coarse"]
        return (
            len(r["losses"]) + r["retained"],
            max((p or 0) for p in r["gate_exit_times_s"]),
            r["max_solver_penetration_mm"],
        )

    worst = max(grid, key=rank)["coarse"]
    replay, xml = run_trial(Trial(**worst["trial"]), trace=True)
    save(root, "worst-tray-trace.json", replay)
    (root / "worst-tray.xml").write_text(xml)
    summary = {
        "provenance": "simulated",
        "coverage": len(grid),
        "timestep_agreement": sum(t["comparison"]["within_window"] for t in grid),
        "reported_total_losses": sum(len(t["coarse"]["losses"]) for t in grid),
        "reported_total_retained": sum(t["coarse"]["retained"] for t in grid),
        "worst": worst,
        "limits": "Uncalibrated numerical tray trial. Does not qualify present motors, real foam, downstream transfer or field motion.",
        "cases": grid,
    }
    save(root, "tray-stability.json", summary)
    return summary


def feed(root, protocol, digest):
    seeds = protocol["heldout_seeds"]
    runs, stats = {}, {}
    for design in ("stock", "passive", "active"):
        seq = [
            simulate(design, seed, load, protocol, digest, SOURCE)
            for seed, load in itertools.product(seeds, ("low", "partial", "full"))
        ]
        runs[design] = [row[0] for row in seq]
        stats[design] = [row[1] for row in seq]
    comparison = {
        kind: compare_runs(runs["stock"], runs[kind], seeds) for kind in ("passive", "active")
    }
    endpoint_cases = {}
    for end in ("left", "right"):
        endpoint_cases[end] = [
            simulate("stock", seed, load, protocol, digest, SOURCE, outlet=end)[1]
            for seed, load in itertools.product(seeds, ("low", "partial", "full"))
        ]
    detailed = {
        "provenance": "simulated",
        "scope": "centerline transport surrogate",
        "protocol_sha256": digest,
        "comparison": comparison,
        "stock_single_outlet_controls": endpoint_cases,
        "statistics": stats,
    }
    save(root, "flow-proxy-comparison.json", detailed)
    save(
        root,
        "flow-proxy-events.json",
        {k: [r.model_dump(mode="json") for r in v] for k, v in runs.items()},
    )
    return detailed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    file = Path("examples/qualification/protocol.json")
    protocol = json.loads(file.read_text())
    print("protocol", sha(file), flush=True)
    t = tray(args.output, protocol)
    print(
        "tray",
        t["coverage"],
        t["timestep_agreement"],
        t["reported_total_losses"],
        t["reported_total_retained"],
        flush=True,
    )
    r = feed(args.output, protocol, sha(file))
    print({k: v["delta_balls_per_s"] for k, v in r["comparison"].items()}, flush=True)

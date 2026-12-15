"""Read one CAD assembly and reevaluate all bolt variants in the isolated worker."""

import json
import math
import sys
from pathlib import Path

from .cad_reopen import reopen
from .fastener_options import CompareFasteners
from .joint_case_worker import classify, evaluate
from .joint_check import JointCase
from .joint_geometry import inspect
from .packages import save, sha


def ranges(results, limit):
    if not limit:
        return {"status": "not_run"}
    by_case = {(c["scenario"], c["load"]): c for c in results}
    rows = []
    for scenario in sorted({c["scenario"] for c in results}):
        low, high = (by_case[scenario, key] for key in [limit.low, limit.high])
        if (
            not low["sites"]
            or not high["sites"]
            or any(case["status"] not in {"within_inputs", "over_limit"} for case in [low, high])
        ):
            return {"status": "unresolved", "scenario": scenario}
        for a, b in zip(low["sites"], high["sites"], strict=True):
            if a["site"] != b["site"]:
                raise ValueError("Mismatched active sites")
            axial = abs(a["external_tension_n"] - b["external_tension_n"])
            shear = math.dist(a["reaction_in_plane_n"], b["reaction_in_plane_n"])
            ratio = max(axial / limit.max_axial_range_n, shear / limit.max_shear_range_n)
            rows.append(
                {
                    "scenario": scenario,
                    "site": a["site"],
                    "axial_range_n": axial,
                    "shear_range_n": shear,
                    "utilization": ratio,
                }
            )
    worst = max(rows, key=lambda item: item["utilization"])
    return {
        "status": "within_inputs" if worst["utilization"] <= 1 else "over_limit",
        "worst": worst,
        "rows": rows,
    }


def run(root):
    payload = json.loads((root / "substitutes.json").read_text())
    request = CompareFasteners.model_validate(payload["request"])
    template = request.model_dump(include=set(JointCase.model_fields))
    _, geometry = reopen(root, payload["pin"]["kind"])
    results = []
    for item in [request, *request.alternatives]:
        case = JointCase.model_validate(template | {"bolts": item.bolts, "friction": item.friction})
        fit = inspect(case, geometry)
        worst, summary, checks = evaluate(case, fit)
        status = classify(fit, checks)
        cycles = (
            ranges(checks, item.cycles)
            if fit["passed"]
            else {"status": "unresolved" if item.cycles else "not_run"}
        )
        results.append(
            {
                "grade": item.bolts.designation,
                "status": status,
                "fit": fit,
                "worst": worst,
                "case_summary": summary,
                "cycles": cycles,
                "cases": checks,
            }
        )
    save(
        root,
        "fastener-checks.json",
        {"variants": results, "step_sha256": sha(root / "assembly.step")},
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))

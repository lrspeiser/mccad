"""Create a revisioned counterbore fixture and draw it through Outpace's public API."""

import argparse
import asyncio
import json
from pathlib import Path

from examples.feature_stack import PROJECT, fixture_source
from examples.project_transfer import workspace


def spec_for(revision, expect):
    return {
        "source": {"kind": "native", "project": PROJECT, "revision": revision},
        "sheets": [
            {"target": "assembly", "title": "Counterbore fixture assembly"},
            {
                "target": "part",
                "part": "plate",
                "title": "Sensor mounting plate",
                "checks": [{"axis": "z", "nominal_mm": expect, "tolerance_mm": 0.02}],
                "section": {"axis": "y", "at_mm": 12, "dxf": True},
                "notes": [
                    "Part origin at the lower-left stock corner before assembly placement.",
                    "Confirm fastener head clearance and material before manufacture.",
                ],
            },
        ],
    }


async def run(out, executable=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    async with workspace(out, str(executable) if executable else None) as call:

        async def accept(trial):
            response = await call(
                "change_commit",
                {
                    "project": PROJECT,
                    "preview": trial["handle"],
                    "revision": trial["revision"],
                },
            )
            return response["revision"]

        initial = await call(
            "change_preview", {"project": PROJECT, "key": "stock", "source": fixture_source()}
        )
        stock = await accept(initial)
        conflict = await call("drawing_plan", spec_for(stock, 12))
        assert not conflict["span_checks_passed"]
        machined = await call(
            "change_preview",
            {
                "project": PROJECT,
                "key": "drill-and-finish",
                "base": stock,
                "operations": [
                    {"op": "feature.suppress", "id": "plate", "step": step, "suppressed": False}
                    for step in ("raise_top", "screw_seats", "edges")
                ],
            },
        )
        accepted = await accept(machined)
        aligned = spec_for(accepted, 12)
        measured = await call("drawing_plan", aligned)
        assert measured["span_checks_passed"] and len(measured["sheets"][1]["openings"]) == 4
        result = await call(
            "drawing_generate", aligned | {"planned_sha256": measured["plan_sha256"]}
        )
        assert result["drawings"]["span_checks_passed"]
        assert (await call("revision_read", {"project": PROJECT}))["revision"] == accepted

    report = {
        "stock": initial,
        "machined": machined,
        "conflict": conflict,
        "measured": measured,
        "drawing": result,
    }
    for entry in report.values():
        entry.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    args = parser.parse_args()
    print(asyncio.run(run(args.workspace.resolve(), args.app_executable))["drawing"]["drawings"])

"""Prepare a read-only qualification decision from this workspace's digital evidence."""

import argparse
import json
from pathlib import Path

from mccad.mixtape_pin import SOURCE
from mccad.packages import save, sha
from mccad.qualification import Evidence, GateRequest, decision

ROWS = {
    "geometry": (
        "verified",
        "failed",
        "Inherited invalid geometry is still present.",
        "mixtape-geometry-audit.json",
    ),
    "joint_travel": (
        "simulated",
        "inconclusive",
        "One turret bounds sweep covers the chosen CAD datum.",
        "mixtape-turret-sweep.json",
    ),
    "tolerance_stack": (
        "verified",
        "failed",
        "The assumed worst case gives negative clearance.",
        "mixtape-tolerance-screen.json",
    ),
    "tray_calibration": (
        "simulated",
        "inconclusive",
        "The numerical tray is awaiting measured calibration.",
        "tray-stability-summary.json",
    ),
    "baseline": (
        "simulated",
        "inconclusive",
        "The baseline is an exploratory centerline simulation.",
        "flow-proxy-summary.json",
    ),
    "heldout_comparison": (
        "simulated",
        "inconclusive",
        "No measured comparison is available.",
        "flow-proxy-summary.json",
    ),
    "structural": (
        "verified",
        "inconclusive",
        "The strip model is a screen with unresolved joints and fatigue.",
        "mixtape-structural-screen.json",
    ),
}


def assemble_report(cassette, protocol, evidence_dir):
    request = GateRequest(
        source=SOURCE, rollback=SOURCE, design=sha(cassette), protocol=sha(protocol)
    )
    evidence = [
        Evidence(
            subject=subject,
            source=SOURCE,
            design=request.design,
            protocol=request.protocol,
            method=method,
            verdict=verdict,
            detail=detail,
            files={file: sha(evidence_dir / file)},
        )
        for subject, (method, verdict, detail, file) in ROWS.items()
    ]
    return {
        "request": request.model_dump(mode="json"),
        "records": [r.model_dump(mode="json") for r in evidence],
        "result": decision(request, evidence),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cassette", type=Path)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    settings = parser.parse_args()
    result = assemble_report(settings.cassette, settings.protocol, settings.evidence)
    save(settings.output.parent, settings.output.name, result)
    print(json.dumps(result["result"], indent=2))

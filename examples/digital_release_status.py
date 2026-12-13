"""Recheck the release gate against reviewed digital evidence and its file digests."""

import argparse
import json
from pathlib import Path

from mccad.packages import save, sha
from mccad.qualification import Evidence, GateRequest, decision

DIGITAL = {
    "display_fidelity": (
        "verified",
        "inconclusive",
        "The stock source passed the full-frame comparison. The review design still requires its own display sign-off.",
        ("full-frame-comparison.json", "mixtape-display-samples.json"),
    ),
    "joint_travel": (
        "simulated",
        "inconclusive",
        "Continuous bounds cover documented independent stock turret commands. Installed zero, hard stops and remaining motion need evidence.",
        ("digital-joints.json", "mixtape-turret-sweep.json"),
    ),
    "load_paths": (
        "verified",
        "inconclusive",
        "The CAD audit flags the hanger side ligament. Final chassis engagement and return retention remain unknown.",
        ("digital-prototype-audit.json", "mixtape-structural-screen.json"),
    ),
    "tolerance_stack": (
        "verified",
        "failed",
        "The fixed-roller layout has a negative margin. The screened roller relocations with clearance introduce hub interference.",
        ("digital-handoff.json", "mixtape-tolerance-screen.json", "digital-roller-relief.json"),
    ),
    "baseline": (
        "simulated",
        "inconclusive",
        "Two levels of stock simulation are available. The full contact stock control requires refinement and physical validation.",
        ("flow-proxy-summary.json", "transport-contact-summary.json"),
    ),
    "structural": (
        "verified",
        "inconclusive",
        "Included cassette stock has CAD mass properties. Pending purchased parts, attachment loads and fatigue remain open.",
        ("digital-prototype-audit.json", "mixtape-structural-screen.json"),
    ),
    "manufacturing": (
        "verified",
        "inconclusive",
        "Assembly solids and DXF profiles match the review BOM. Final tolerance and fastening specifications are pending.",
        ("digital-prototype-audit.json", "cassette-fit-summary.json"),
    ),
}


def check(path):
    report = json.loads(path.read_text())
    request = GateRequest.model_validate(report["request"])
    evidence = {row["subject"]: row for row in report["records"]}
    for subject, (method, verdict, detail, names) in DIGITAL.items():
        evidence[subject] = {
            "subject": subject,
            "source": request.source,
            "design": request.design,
            "protocol": request.protocol,
            "method": method,
            "verdict": verdict,
            "detail": detail,
            "files": {name: sha(path.parent / name) for name in names},
        }
    for record in evidence.values():
        for name, digest in record["files"].items():
            if name != Path(name).name or digest != sha(path.parent / name):
                raise ValueError(f"unstable release evidence {name}")
    records = [Evidence.model_validate(row) for row in evidence.values()]
    return report | {
        "records": [row.model_dump(mode="json") for row in records],
        "result": decision(request, records),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("report", type=Path)
    args = cli.parse_args()
    result = check(args.report)
    save(args.report.parent, args.report.name, result)

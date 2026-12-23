"""Export compact motion evidence over MCP. Keep credentials and team geometry local."""

import argparse
import asyncio
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from examples.intake_motion import CASES
from examples.project_transfer import workspace
from examples.reefscape_report import read


async def report(out, exe, dest):
    files = {}
    async with workspace(out, exe) as call:
        handles = []
        for name in CASES:
            receipt = json.loads((out / f"motion-{name}.json").read_text())
            handles.append(receipt["handle"])
            for key in (
                "inputs.json",
                "candidate.json",
                "config.json",
                "summary.json",
                "motion.json",
                "handoff.json",
                "mounts.json",
                "adjusted.json",
                "conditional.json",
                "fixed.json",
                "drive-sensitivity.csv",
                "bridge-1.step",
                "bridge-2.step",
            ):
                if key.startswith("bridge") and not receipt["summary"]["mounts"]:
                    continue
                data = await read(call, receipt["handle"], key, receipt["sha256"][key])
                files[name + "/" + key] = data
        study = await call("robot_motion_compare", {"handles": handles})
        files["comparison.json"] = json.dumps(study, indent=2).encode()
    files["README.txt"] = (
        b"Read comparison.json and then summary.json for each run. Host comes first. Millimeters and degrees.\n"
        b"short = 971 stow +86 and pickup -23. shallow = 971 pickup -16. lower = 2046 intake on 971 at -8.\n"
        b"limit = 2046 intake on 971 at -7. refined = short. Both use 1 degree travel intervals.\n"
        b"remount = 2046 intake on 971 moved to +280 forward, +20 up and -3 degrees. Check the longer span.\n"
        b"motion.json links sampled poses to pairs. handoff.json contains prescribed pipe trials and optional rocker travel.\n"
        b"Open bridge-1.step and bridge-2.step together at the origin. These are concepts, not fabrication releases.\n"
        b"Fixed and adjusted deny unverified pickups. Conditional assumes perfect handoff. No hardware outcomes measured.\n"
        b"Guide at https://github.com/lrspeiser/outpace/blob/mccad-workspace-cost/docs/intake-motion.md\n"
    )
    if any(
        re.search(rb"/Users/|[a-f0-9]{32}\.[a-f0-9]{64}", payload) for payload in files.values()
    ):
        raise ValueError("Unexpected local identifier in report")
    with ZipFile(dest, "w", compression=ZIP_DEFLATED) as z:
        for name, payload in sorted(files.items()):
            z.writestr(name, payload)
    print(len(files), "files verified")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("workspace", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--exe")
    a = cli.parse_args()
    asyncio.run(report(a.workspace.resolve(), a.exe, a.destination))

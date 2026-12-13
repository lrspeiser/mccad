"""Run the design-view-revise trial through a real local MCP session."""

import argparse
import asyncio
import base64
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from shutil import copyfile
from zipfile import ZIP_DEFLATED, ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.api import outputs
from mccad.packages import save, sha

EXAMPLE = Path(__file__).with_name("robot-trial") / "practice.json"


async def issue(client, request, target):
    result = await client.call_tool("design_synthesize", {"request": request})
    if result.isError or not result.structuredContent:
        raise ValueError(result.content)
    report = result.structuredContent
    if report["outcome"] != "selected":
        raise ValueError(report)
    bundle = report["bundle"]
    root = outputs() / "v2" / bundle["run"]
    step = "drivetrain.step" if request["requirement"]["include_vendor_step"] else "assembly.step"
    for name in (step, "robot.glb", "buy.csv", "cargo_deck.dxf"):
        sample = await client.call_tool(
            "artifact_read", {"request": {"handle": bundle["handle"], "name": name, "limit": 128}}
        )
        with (root / name).open("rb") as stream:
            assert stream.read(128) == base64.b64decode(sample.structuredContent["base64"])
        assert sample.structuredContent["sha256"] == bundle["sha256"][name]
    target.mkdir(parents=True, exist_ok=True)
    archive = target / "robot-files.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=5) as out:
        for name, digest in bundle["sha256"].items():
            file = root / name
            if sha(file) != digest:
                raise ValueError(f"changed artifact {name}")
            out.write(file, name)
        out.write(root / "manifest.json", "manifest.json")
    for name in (
        step,
        "robot.glb",
        "buy.csv",
        "cargo_deck.dxf",
        "cargo-post.pdf",
        "shop.pdf",
        "decision.json",
        "payload-check.json",
    ):
        copyfile(root / name, target / name)
    print(f"{target.name} {bundle['revision']} {root}", flush=True)
    return report, root, archive


async def run(request, target, detailed, revise):
    request["requirement"]["include_vendor_step"] = detailed
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        first, root, archive = await issue(client, request, target / "first-design")
        revisions = [record(first, root, archive)]
        if revise:
            edit = deepcopy(request)
            edit["base"] = first["bundle"]["revision"]
            edit["requirement"]["payload"]["max_sag_mm"] = 0.35
            second, root, archive = await issue(client, edit, target / "stiffer-platform")
            revisions.append(record(second, root, archive))
            assert (
                revisions[1]["trial"]["payload"]["thickness_mm"]
                > revisions[0]["trial"]["payload"]["thickness_mm"]
            )
            data = json.loads((root / "provenance.json").read_text())
            assert data["parent"] == first["bundle"]["revision"]
        save(target, "comparison.json", {"project": request["project"], "revisions": revisions})
        print(json.dumps(revisions, indent=2))


def record(report, root, archive):
    bundle = report["bundle"]
    attempts = report["attempts"]
    selected = next(row for row in attempts if row["id"] == report["selected"])
    return {
        "revision": bundle["revision"],
        "trial": selected["parameters"],
        "evaluation_count": report["screen"]["evaluated"],
        "screen_passed": report["screen"]["screen_passed"],
        "verification": selected["verification"],
        "solids": bundle["solids"],
        "vendor": bundle["swerve"]["vendor"],
        "mass_budget": bundle["swerve"]["mass_budget"],
        "archive_sha256": sha(archive),
        "viewer_sha256": bundle["sha256"]["robot.glb"],
        "step_sha256": json.loads((root / "viewer-check.json").read_text())["step_sha256"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", type=Path, default=EXAMPLE)
    parser.add_argument("--output", type=Path, default=Path("out/robot-trial"))
    parser.add_argument("--detailed", action="store_true")
    parser.add_argument("--revise", action="store_true")
    args = parser.parse_args()
    brief = json.loads(args.brief.read_text())
    asyncio.run(run(brief, args.output, args.detailed, args.revise))

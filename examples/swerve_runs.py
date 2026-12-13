"""Issue the 27 inch example through the real stdio server on the same machine."""

import argparse
import asyncio
import base64
import json
import os
import sys
from pathlib import Path
from shutil import copyfile
from zipfile import ZIP_DEFLATED, ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.api import outputs
from mccad.packages import sha

BASE = Path(__file__).parent / "swerve"


async def run(dest, detailed, outfit=False):
    request = json.loads(
        ((BASE.with_name("outfit") if outfit else BASE) / "drive.json").read_text()
    )
    if not detailed:
        request["project"] += "-frame"
        request["requirement"]["include_vendor_step"] = False
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name, req):
            msg = await client.call_tool(name, {"request": req})
            if msg.isError:
                raise ValueError(msg.content)
            return msg.structuredContent

        response = await call("design_synthesize", request)
        if response["outcome"] != "selected":
            raise ValueError(response["attempts"])
        bundle = response["bundle"]
        root = outputs() / "v2" / bundle["run"]
        filename = "drivetrain.step" if detailed else "assembly.step"
        # Check both ends of the actual signed artifact across the MCP boundary.
        path = root / filename
        for offset in (0, path.stat().st_size - 512):
            chunk = await call(
                "artifact_read",
                {"handle": bundle["handle"], "name": filename, "offset": offset, "limit": 512},
            )
            with path.open("rb") as f:
                f.seek(offset)
                assert f.read(512) == base64.b64decode(chunk["base64"])
            assert chunk["sha256"] == bundle["sha256"][filename]
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / ("wcp-x2-drive.zip" if detailed else "wcp-x2-frame.zip")
    if outfit:
        archive = dest / ("wcp-x2-fitted.zip" if detailed else "wcp-x2-fitted-frame.zip")
    # No vendor STEP is included in the Git fixture. Local examples retain the signed original in MCCAD_OUT.
    with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=6) as z:
        for k, digest in bundle["sha256"].items():
            source = root / k
            if sha(source) != digest:
                raise ValueError("changed file " + k)
            z.write(source, k)
            if (
                detailed
                or (
                    outfit
                    and k
                    in {
                        "assembly.step",
                        "part-pan.step",
                        "pan.dxf",
                        "buy.csv",
                        "drill.csv",
                        "make.csv",
                        "wiring.csv",
                        "can.csv",
                        "shop.pdf",
                        "drawing-check.json",
                        "mass-budget.json",
                    }
                )
                or (
                    not outfit
                    and k.endswith((".pdf", ".dxf", ".step", ".csv"))
                    and not k.startswith("group-")
                )
            ):
                copyfile(source, dest / k)
        z.write(root / "manifest.json", "manifest.json")
    print(
        json.dumps(
            {
                "revision": bundle["revision"],
                "bundle": str(root),
                "archive": str(archive),
                "sha256": sha(archive),
                "mass_g": bundle["mass_g"],
                "vendor": bundle["swerve"]["vendor"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--detailed", action="store_true")
    ap.add_argument("--dest", type=Path)
    ap.add_argument("--outfit", action="store_true")
    args = ap.parse_args()
    if args.outfit:
        BASE = BASE.with_name("outfit")
    dest = args.dest or (
        Path("out/wcp-x2-fitted" if args.outfit else "out/wcp-x2-drive")
        if args.detailed
        else BASE / "results"
    )
    asyncio.run(run(dest, args.detailed, args.outfit))

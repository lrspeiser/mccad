"""Export a matching intake study from the active Design using only Outpace MCP."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(args):
    params = StdioServerParameters(command=str(args.app / "Contents/MacOS/McCAD"), args=["--mcp"])
    async with stdio_client(params) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(name, **data):
            r = await client.call_tool(name, {"request": data})
            if r.isError:
                raise RuntimeError(r.content[0].text[:300])
            return r.structuredContent or json.loads(r.content[0].text)

        active = (await call("viewer_files"))["library"]["active"]
        if not active or not active.startswith("design/"):
            raise ValueError("Open a design with a current flow study.")
        _, project, branch = active.split("/")
        keys = {"project": project, "branch": branch}
        before = await call("viewer_design_preview", **keys, comparison=True)
        pair = before["comparison"]
        inputs = pair.get("contact_request")
        if not inputs:
            raise ValueError("This study has no supported pair of paths.")
        if args.speed is not None:
            inputs["speed_m_s"] = args.speed
        if args.traction is not None:
            inputs["traction"] = args.traction
        print("Paired layouts", pair["initial"], flush=True)
        start = time.monotonic()
        report = await call("viewer_path_compare", **inputs)
        print(f"Physics and replay returned in {time.monotonic() - start:.2f} s")
        after = await call("viewer_design_preview", **keys)
        if any(after[k] != before[k] for k in ("brief_version", "confirmed", "question")):
            raise ValueError("The active design changed during comparison.")
        args.output.mkdir(exist_ok=False, parents=True)
        (args.output / "layouts.html").write_text(pair["html"], encoding="utf8")
        (args.output / "replay.html").write_text(report.pop("html"), encoding="utf8")
        report["layouts"] = pair["initial"]
        (args.output / "trials.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        for condition, rows in report["summary"].items():
            for name, row in zip("AB", rows, strict=True):
                print(condition, name, row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New private folder for reports")
    parser.add_argument("--app", type=Path, default=Path("/Applications/Outpace.app"))
    parser.add_argument("--speed", type=float, help="Drive speed in m/s on both paths")
    parser.add_argument("--traction", type=float, help="Coefficient of friction on both drives")
    asyncio.run(exercise(parser.parse_args()))

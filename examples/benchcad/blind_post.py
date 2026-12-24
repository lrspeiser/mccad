"""Measure an interrupted last save over read-only MCP, with no feedback to a solver."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from quality_grade import manifest


def verify_frozen(folder):
    if json.loads((folder / "frozen.json").read_bytes()) != manifest(folder):
        raise ValueError("Proposal changed after the deadline")
    meta = json.loads((folder / "result.json").read_bytes())
    name = meta["answer"]
    if not name or not meta["timeout"]:
        raise ValueError("Expected an interrupted saved answer")
    from envs.common.submission import assembly_of, parse

    from mccad.assembly_verifier import verify

    placed = assembly_of(parse(folder / name / "submission"))
    checks = verify({part.name: part.obj.val() for part in placed.children})
    return checks


def serve(folder):
    server = FastMCP("Outpace read-only verification")

    @server.tool()
    def assembly_verify() -> dict:
        """Inspect the single frozen assembly. No edits or reference data."""
        return verify_frozen(folder)

    server.run()


async def run():
    for meta in Path("runs").glob("*/*/result.json"):
        d = meta.parent
        result = json.loads(meta.read_bytes())
        name = result["answer"]
        if not name or (d / name / "verification.json").is_file() or not result["timeout"]:
            continue
        if not (d / "frozen.json").exists() or (d / "post-check.json").exists():
            continue
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(Path(__file__).resolve()), str(d)],
            env={"PYTHONPATH": os.environ["PYTHONPATH"], "PATH": os.environ["PATH"]},
        )
        start = time.monotonic()
        async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            r = await session.call_tool("assembly_verify", {})
            if r.isError:
                raise ValueError(str(r.content)[:200])
            data = r.structuredContent or json.loads(r.content[0].text)
            data["seconds"] = round(time.monotonic() - start, 3)
            data["after_deadline"] = True
            (d / "post-check.json").write_text(json.dumps(data, indent=2))
            print("Post-deadline screen", d, data["seconds"], flush=True)


if __name__ == "__main__":
    if sys.argv[1:]:
        serve(Path(sys.argv[1]))
    else:
        asyncio.run(run())

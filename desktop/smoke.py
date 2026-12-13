"""Run the packaged app as an MCP server and verify the Mac viewer handoff."""

import argparse
import asyncio
import json
import os
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test(bundle, workspace, revise_preview=False):
    server = StdioServerParameters(
        command=str(bundle / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env=dict(os.environ) | {"MCCAD_OUT": str(workspace)},
    )
    repo = Path(__file__).resolve().parents[1]
    req = json.loads((repo / "examples/robot-trial/practice.json").read_text())
    req["project"] = "desktop-robot"

    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert {"design_synthesize", "desktop_present", "desktop_context"} <= names

        async def call(name, arguments=None):
            result = await client.call_tool(name, arguments or {})
            if result.isError:
                raise RuntimeError(result.content)
            return result.structuredContent

        prior = None
        if revise_preview:
            prior = await call("desktop_context")
            assert prior["viewer_open"] and prior["part"] == "cargo_reference", prior
            assert prior["offset_mm"] == [0, 0, -155] and "battery" in prior["candidate_clashes"]
            parent = await call("revision_read", {"request": {"project": req["project"]}})
            req["base"] = parent["revision"]
            req["requirement"]["payload"]["max_sag_mm"] = 0.35
        first = await call("design_synthesize", {"request": req})
        assert first["outcome"] == "selected"
        bundle = first["bundle"]
        show = await call(
            "desktop_present",
            {
                "request": {"handle": bundle["handle"], "highlights": ["cargo_deck"]},
            },
        )
        assert show["run"] == bundle["run"] and show["viewer_file"] == "robot.glb"
        path = workspace / "v2" / show["run"] / show["viewer_file"]
        assert path.read_bytes()[:4] == b"glTF"
        assert json.loads((workspace / "desktop/present.json").read_text())["run"] == show["run"]
        state = await call("desktop_context")
        if revise_preview:
            for _ in range(12):
                if state.get("run") == show["run"] and state["viewer_open"]:
                    break
                await asyncio.sleep(1)
                state = await call("desktop_context")
            assert state.get("run") == show["run"] and state["viewer_open"], state
            assert bundle["swerve"]["payload"]["deck_sag_mm"] <= 0.35
    print(
        json.dumps(
            {
                "run": show["run"],
                "revision": bundle["revision"],
                "viewer": str(path),
                "mcp_tools": sorted(names),
                "viewer_context": state,
                "prior_context": prior,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    q = argparse.ArgumentParser()
    q.add_argument("app", type=Path)
    q.add_argument("workspace", type=Path)
    q.add_argument("--revise-preview", action="store_true")
    args = q.parse_args()
    asyncio.run(test(args.app.resolve(), args.workspace.resolve(), args.revise_preview))

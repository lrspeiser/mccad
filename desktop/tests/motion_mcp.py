"""Export and verify Simulate through the same project-scoped Mac MCP session."""

import argparse
import asyncio
import base64
import json
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(args):
    key = {"project": args.project, "branch": args.branch}
    env = {"MCCAD_OUT": str(args.workspace.resolve())} if args.workspace else None
    params = StdioServerParameters(command=str(args.executable.resolve()), args=["--mcp"], env=env)
    args.dest.mkdir(parents=True, exist_ok=True)
    async with stdio_client(params) as transport, ClientSession(*transport) as client:
        await client.initialize()

        async def call(tool, **payload):
            result = await client.call_tool(
                tool, {"request": {**key, **payload}}, read_timeout_seconds=timedelta(seconds=260)
            )
            if result.isError:
                raise ValueError(result.content[0].text[:420])
            return result.structuredContent or json.loads(result.content[0].text)

        before = await call("workflow_read")
        chat = await call("project_chat_read")
        preview = "viewer_design_preview"
        current = await call(preview, section="options")
        result = await call(preview, section="simulate")
        assert result["presentation"] == "concept_motion" and result["verified_physics"] is False
        assert result["review_version"] == before["review_version"]
        print(
            "Review",
            result["review_version"],
            "selection",
            result.get("chosen"),
            "motion",
            result["concepts"],
            flush=True,
        )
        (args.dest / "motion.json").write_text(json.dumps(result, indent=2))
        for n in args.frames:
            data = await call(preview, section="simulate", image=True, position=n / 100)
            png = base64.b64decode(data.pop("png_base64"), validate=True)
            assert png.startswith(b"\x89PNG") and data["concepts"] == result["concepts"]
            (args.dest / f"frame-{n:03}.png").write_bytes(png)
            print(n, [row["phase"] for row in data["views"]], flush=True)
        if args.movie:
            data = await call(preview, section="simulate", movie=True)
            clip = base64.b64decode(data["mp4_base64"], validate=True)
            assert clip[4:8] == b"ftyp"
            (args.dest / "motion.mp4").write_bytes(clip)
            print("Motion movie", len(clip), "bytes", flush=True)
        if args.environment:
            data = await call(preview, section="environment", image=True)
            (args.dest / "environment.png").write_bytes(
                base64.b64decode(data["png_base64"], validate=True)
            )
        assert current == await call(preview, section="options")
        assert before == await call("workflow_read")
        assert chat == await call("project_chat_read")
        print("Verified unchanged project, conversation and choice.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project")
    parser.add_argument("dest", type=Path)
    parser.add_argument("--branch", default="main")
    parser.add_argument(
        "--executable", type=Path, default=Path("/Applications/Outpace.app/Contents/MacOS/McCAD")
    )
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--movie", action="store_true")
    parser.add_argument("--environment", action="store_true")
    parser.add_argument("--frames", nargs="*", type=int, default=[0, 25, 50, 75, 100])
    asyncio.run(exercise(parser.parse_args()))

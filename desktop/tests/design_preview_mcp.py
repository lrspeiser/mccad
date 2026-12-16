"""Export active Design choice diagrams through Outpace MCP. Pass --show to test the viewer."""

import argparse
import asyncio
import base64
import json
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def exercise(app, output, show):
    params = StdioServerParameters(command=str(app / "Contents/MacOS/McCAD"), args=["--mcp"])
    async with stdio_client(params) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(name, **data):
            r = await client.call_tool(name, {"request": data})
            if r.isError:
                raise RuntimeError(r.content[0].text[:300])
            return r.structuredContent or json.loads(r.content[0].text)

        active = (await call("viewer_files"))["library"]["active"]
        kind, project, branch = active.split("/")
        assert kind == "design"
        keys = {"project": project, "branch": branch}
        tool = "viewer_design_preview"
        before = await call(tool, **keys)
        print(before["question"], "Saved", before["confirmed"], flush=True)
        output.mkdir(exist_ok=True, parents=True)

        async def verify(result):
            for _ in range(50):
                await asyncio.sleep(0.2)
                state = await call("viewer_context", command=result["command"])
                receipt = state["receipt"]
                if receipt["status"] == "rejected":
                    raise RuntimeError(receipt["error"])
                visible = state.get("viewport", {}).get("design_diagram", {})
                if receipt["status"] != "applied" or visible.get("selected") != result["selected"]:
                    continue
                if visible.get("route") and result.get("preview"):
                    layout = "high" if visible["route"] == "detour" else "low"
                    if visible.get("layout") != result["preview"][layout]["id"]:
                        continue
                assert receipt["selected"] == visible["selected"]
                assert visible["units"] == result["units"]
                print("Displayed", visible, flush=True)
                return
            raise RuntimeError(f"Diagram not visible. Last receipt {receipt}, diagram {visible}")

        try:
            for i, label in enumerate(before["choices"], 1):
                result = await call(tool, **keys, choice=label, show=show, image=True)
                assert result["selected"] == label and result["confirmed"] == before["confirmed"]
                if show:
                    await verify(result)
                image = base64.b64decode(result["png_base64"], validate=True)
                assert image.startswith(b"\x89PNG")
                print(label, result.get("preview"), flush=True)
                (output / f"choice-{i}.png").write_bytes(image)
        finally:
            if show:
                await verify(await call(tool, **keys, show=True))
        assert await call(tool, **keys) == before
        print("Saved choice and brief version unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--app", type=Path, default=Path("/Applications/Outpace.app"))
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    asyncio.run(exercise(args.app, args.output, args.show))

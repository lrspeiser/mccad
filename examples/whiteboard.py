"""Recover the bench stop from three projected outlines using local MCP, without chat."""

import argparse
import asyncio
import base64
import json
from pathlib import Path

from examples.project_transfer import workspace


async def replay(out, app):
    data = json.loads(
        Path(__file__).with_name("sketch-chat").joinpath("bench-stop.json").read_text()
    )
    async with workspace(out, app) as call:
        submitted = await call("sketch_submit", data)
        scope = {"project": data["project"], "sketch": submitted["sketch"]}
        drawing = await call("sketch_read", scope | {"include_png": True})
        (out / "drawing.png").write_bytes(base64.b64decode(drawing["png"]))
        session = await call(
            "agent_session_start", scope | {"brief": "Trace the views at 100 mm overall width."}
        )

        async def action(name, **args):
            return await call(
                "agent_session_tool",
                {"session": session["session"], "tool": name, "arguments": args},
            )

        await action(
            "set_brief_checks",
            contract={
                "checks": [
                    {
                        "kind": "span",
                        "axis": "x",
                        "label": "Width",
                        "minimum": 99.9,
                        "maximum": 100.1,
                    }
                ]
            },
        )
        result = await action("sketch_preview", width_mm=100, label="Bench stop")
        check = result["image_check"]
        (out / "projections.json").write_text(json.dumps(check, indent=2) + "\n")
        for view in ("front", "right", "top"):
            evidence = check if view == "top" else check[view]
            print(view, evidence["projected_mm"], f"silhouette IoU {evidence['iou']:.2%}")
        if not result["ready"] or check["status"] != "passed":
            raise ValueError("Review the preview and its projections before use")
        print("Review the STEP preview at", out / "v2" / result["id"] / "assembly.step")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for this local workspace")
    parser.add_argument("--app", help="Path to Outpace.app/Contents/MacOS/McCAD")
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True)
    asyncio.run(replay(args.output.resolve(), args.app))

"""Exercise the Make button in an isolated native project with a completed CAD preview."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(app, root, generate):
    assert (root / "workspace").is_dir() and (root / "test").is_file()
    host = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(root), str(app)],
    )
    backend = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={"MCCAD_OUT": str(root / "workspace"), "MCCAD_STUDIO_DIR": str(root / "studio")},
    )
    async with (
        stdio_client(host) as native,
        ClientSession(*native) as user,
        stdio_client(backend) as io,
        ClientSession(*io) as mcp,
    ):
        await user.initialize()
        await mcp.initialize()

        async def call(tool, **args):
            local = tool.startswith("user_")
            result = await (user if local else mcp).call_tool(
                tool, args if local else {"request": args}
            )
            assert not result.isError, result.content[0].text[:250]
            return result.structuredContent or json.loads(result.content[0].text)

        first = await call("user_view")
        key = {"project": first["project"], "branch": "main"}
        chat = await call("project_chat_read", **key)
        assert (
            not first["running"] and first.get("draftBytes", 0) == 0 and len(chat["options"]) == 1
        )
        target = {**key, "run": chat["options"][0]["id"]}
        before = await call("make_guide_read", **target)
        print(
            "Model",
            key["project"],
            len(before["items"]),
            sum(i["quantity"] for i in before["items"]),
        )
        for _ in range(20):
            if (await call("viewer_context")).get("run") == target["run"]:
                break
            await asyncio.sleep(0.5)
        else:
            raise ValueError("Open the saved preview in the test project")
        if generate:
            assert before["guide"] is None
            packet = await call("viewer_make_guide", **target, confirm=True)
        else:
            packet = await call("workflow_focus", **key, panel="make")
        for _ in range(25):
            await asyncio.sleep(0.5)
            r = (await call("viewer_context", command=packet["command"]))["receipt"]
            if r["status"] != "queued":
                break
        assert r["status"] == "applied", r
        start = time.monotonic()
        print("Command", r["status"])
        while (state := await call("user_view"))["running"]:
            await asyncio.sleep(3)
            assert time.monotonic() - start < 1560
        assert not state.get("error"), state
        await asyncio.sleep(4)
        state = await call("user_view", capture="guide" if generate else "reopened")
        assert state["panel"] == "make", state
        data = await call("make_guide_read", **target)
        result = await call("project_chat_read", **key)
        assert chat["options"] == result["options"] and chat.get("revision") == result.get(
            "revision"
        )
        assert sum(m["role"] == "user" for m in result["messages"]) == sum(
            m["role"] == "user" for m in chat["messages"]
        ) + int(generate)
        guide = data["guide"]
        assert guide and not data["stale"]
        assert sorted(k for line in guide["instructions"] for k in line["items"]) == sorted(
            row["id"] for row in data["items"]
        )
        assert guide["steps"] and all(step["check"] for step in guide["steps"])
        if not generate:
            assert guide == before["guide"]
        print(
            "Verified Make guide",
            len(data["items"]),
            "lines",
            len(guide["steps"]),
            "steps, CAD unchanged",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--generate", action="store_true", help="Use one real CAD Chat turn")
    args = parser.parse_args()
    asyncio.run(check(args.app.resolve(), args.folder.resolve(), args.generate))

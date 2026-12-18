"""Follow two Agent comments in a real native chat, including after a relaunch."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROMPT = (
    "Design a handheld can opener that stays seated when I relax my grip. "
    "Send a short progress update about the rim grip before reading my project. "
    "Read the project, then send a second progress update comparing a squeeze handle "
    "with a broad palm lever before saving a short brief. Finish with a one-sentence "
    "recommendation. No CAD or options yet."
)


async def call(client, tool, **kw):
    response = await client.call_tool(tool, kw)
    assert not response.isError, response.content[0].text[:250]
    result = response.structuredContent or json.loads(response.content[0].text)
    assert not result.get("rejected"), result.get("rejected")
    return result


async def run(app, root):
    if (root / "workspace").exists():
        raise ValueError("Use an empty isolated test folder")
    native = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(root), str(app)],
    )
    backend = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={"MCCAD_OUT": str(root / "workspace"), "MCCAD_STUDIO_DIR": str(root / "studio")},
    )
    async with stdio_client(backend) as engine, ClientSession(*engine) as mcp:
        await mcp.initialize()
        async with stdio_client(native) as io, ClientSession(*io) as user:
            await user.initialize()
            first = await call(user, "user_new_design")
            assert first["mode"] == "agent" and not first["messages"]
            key = {"project": first["project"], "branch": "main"}

            async def transcript():
                return (await call(mcp, "project_chat_read", request=key))["messages"]

            await call(user, "user_type", text=PROMPT)
            start = time.monotonic()
            state = await call(user, "user_return")
            assert state["running"]
            observed = []
            while state["running"]:
                await asyncio.sleep(1)
                assert time.monotonic() - start < 900
                state = await call(user, "user_view")
                updates = [m for m in await transcript() if m.get("progressUpdate")]
                assert updates[: len(observed)] == observed
                if len(updates) > len(observed) and state["running"]:
                    observed = updates
                    snap = await call(user, "user_view", capture=f"working-{len(updates)}")
                    print(
                        "Live", round(time.monotonic() - start, 1), len(updates), snap["messages"]
                    )
            await asyncio.sleep(1)
            end = await call(user, "user_view", capture="finished")
            assert not end.get("error") and end["linked"], end
            messages = await transcript()
            assert [m["text"] for m in messages if m["role"] == "user"] == [PROMPT]
            assert len(observed) >= 2, "Model must send two separate live comments"
            assert observed == [m for m in messages if m.get("progressUpdate")]
            assert messages[-1]["role"] == "assistant" and not messages[-1].get("progressUpdate")
            assert end["messages"] == len(messages)
            print("Finished", round(time.monotonic() - start, 1), end["messages"])
        async with stdio_client(native) as io, ClientSession(*io) as reopened:
            await reopened.initialize()
            state = await call(reopened, "user_view")
            if state["project"] != key["project"]:
                await call(reopened, "user_open", **key)
            await asyncio.sleep(1)
            state = await call(reopened, "user_view", capture="reopened")
            assert state["project"] == key["project"] and state["messages"] == len(messages)
            assert await transcript() == messages
            print("Verified retained updates after relaunch", len(observed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.app.resolve(), args.folder.resolve()))

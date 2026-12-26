"""Click + New in Projects, type in the native composer and press Return."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run(args):
    root = args.folder.resolve()
    app = args.app.resolve()
    if (root / "workspace").exists():
        raise ValueError("Prepare an empty isolated folder")
    native = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(root), str(app)],
    )
    backend = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={"MCCAD_OUT": str(root / "workspace"), "MCCAD_STUDIO_DIR": str(root / "studio")},
    )
    async with (
        stdio_client(native) as io,
        ClientSession(*io) as user,
        stdio_client(backend) as engine,
        ClientSession(*engine) as mcp,
    ):
        await user.initialize()
        await mcp.initialize()

        async def call(name, channel=user, **kw):
            response = await channel.call_tool(name, kw)
            assert not response.isError, response.content[0].text[:250]
            d = response.structuredContent or json.loads(response.content[0].text)
            assert not d.get("rejected"), d.get("rejected")
            return d

        before = await call("user_view")
        # Fixed-size native host. Use the visible button including its enabled state.
        await call("user_click", x=181, y=28)
        await asyncio.sleep(0.55)
        new = await call("user_view")
        assert (
            before["project"] != new["project"] and new["mode"] == "agent" and not new["messages"]
        )
        opening = await call("user_view", capture="opening")
        print("New Project", opening, flush=True)
        assert opening.get("composerWidth", 0) > 400 and opening["composerFocused"]
        key = {"project": new["project"], "branch": "main"}
        await call("user_type", text=args.text)
        ready = await call("user_view", capture="typed")
        assert (
            ready["draftBytes"] == len(args.text.encode())
            and not ready["running"]
            and not ready["messages"]
        )
        if args.tools:
            # Collapsing Projects or a project should never switch chats.
            for name, y in (("projects", 75), ("project", 112)):
                for state in ("closed", "open"):
                    await call("user_click", x=18, y=y)
                    await asyncio.sleep(0.4)
                    view = await call("user_view", capture=name + "-" + state)
                    assert view["project"] == new["project"] and view["topic"] == "design"
                    assert view["draftBytes"] == ready["draftBytes"] and not view["running"]
            if not args.send:
                # New projects start with Design. No empty task threads to navigate.
                await call("user_click", x=182, y=29)
                await asyncio.sleep(0.6)
                other = await call("user_view", capture="other-project")
                assert other["project"] != new["project"] and not other["draftBytes"]
                assert not other["messages"] and other["topic"] == "design"
                await call("user_click", x=92, y=219)
                await asyncio.sleep(0.65)
                back = await call("user_view", capture="draft-back")
                assert back["project"] == new["project"] and back["topic"] == "design"
                assert back["draftBytes"] == ready["draftBytes"] and not back["running"]
                print("Verified Projects, + New, Design and restoration of unsent text", flush=True)
        if not args.send:
            return
        start = time.monotonic()
        state = await call("user_return")
        assert state["running"], state
        await asyncio.sleep(1.0)
        state = await call("user_view", capture="sent")
        print("After Return", state, flush=True)
        assert state["draftBytes"] == 0
        assert state["composerWidth"] > 400 and state["composerFocused"]
        await call("workflow_focus", mcp, request={**key, "panel": "environment"})
        for _ in range(24):
            await asyncio.sleep(0.25)
            state = await call("user_view")
            if state.get("panel") == "environment":
                break
        assert state["panel"] == "environment"
        await call("user_view", capture="environment")
        await call("workflow_focus", mcp, request={**key, "panel": "library"})
        while state["running"]:
            await asyncio.sleep(2)
            assert time.monotonic() - start < 1560
            state = await call("user_view")
        elapsed = round(time.monotonic() - start, 2)
        await asyncio.sleep(1)
        end = await call("user_view", capture="reply")
        chat = await call("project_chat_read", mcp, request=key)
        doc = await call("workflow_read", mcp, request=key)
        assert end["linked"] and not end.get("error"), end
        assert [m["text"] for m in chat["messages"] if m["role"] == "user"] == [args.text]
        assert any(m["role"] == "assistant" for m in chat["messages"]) or chat.get("questions")
        print(
            "Verified one user message and linked Agent response",
            elapsed,
            "seconds",
            end["panel"],
            "notes",
            len(doc["notes"]),
        )
        (root / "result.json").write_text(
            json.dumps({"end": end, "chat": chat, "doc": doc, "seconds": elapsed})
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("text")
    parser.add_argument(
        "--tools", action="store_true", help="Check Projects navigation preserves unsent text"
    )
    parser.add_argument("--send", action="store_true", help="Spend a real Codex turn")
    asyncio.run(run(parser.parse_args()))

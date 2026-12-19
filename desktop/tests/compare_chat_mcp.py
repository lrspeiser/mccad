"""Run one mode with identical user text in a new isolated native test folder."""

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run(args):
    folder = args.folder.resolve()
    app = args.app.resolve()
    if args.parallel_design is not None and (args.mode != "agent" or args.gallery):
        raise ValueError("Parallel design is only available for Agent messages")
    if args.gallery and (args.messages or not args.resume):
        raise ValueError("Use --resume --gallery without sending messages")
    if not args.messages and not args.gallery:
        raise ValueError("Supply user messages or --resume --gallery")
    if not re.fullmatch(r"[a-z0-9_-]{1,42}", args.prefix):
        raise ValueError("Use a short filename prefix")
    if args.resume and not (folder / "workspace").is_dir():
        raise ValueError("Nothing to resume")
    if (folder / "workspace").exists() and not args.resume:
        raise ValueError("Use a new test folder for each mode, or --resume to continue this test")
    native = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(folder), str(app)],
    )
    engine = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={"MCCAD_OUT": str(folder / "workspace"), "MCCAD_STUDIO_DIR": str(folder / "studio")},
    )
    async with (
        stdio_client(native) as io,
        ClientSession(*io) as user,
        stdio_client(engine) as backend,
        ClientSession(*backend) as client,
    ):
        await user.initialize()
        await client.initialize()

        async def call(channel, tool, **kw):
            res = await channel.call_tool(tool, kw)
            if res.isError:
                raise RuntimeError(res.content[0].text[:320])
            data = res.structuredContent or json.loads(res.content[0].text)
            if "rejected" in data:
                raise RuntimeError(data["rejected"])
            return data

        state = await call(user, "user_view")
        if not args.resume:
            assert state["mode"] == "agent" and not state["messages"]
        if args.gallery:
            assert state["mode"] == args.mode and not state["running"]
            key = {"project": state["project"], "branch": "main", "limit": 100}
            chat = await call(client, "project_chat_read", request=key)
            steps = [m["iteration"] for m in chat["messages"] if m.get("iteration")]
            for index, item in enumerate(steps + chat.get("options", []), 1):
                stem = args.prefix + str(index)
                await call(user, "user_preview", run=item["id"], capture=stem)
                if not (folder / (stem + "-cad.png")).exists():
                    raise RuntimeError("No 3D canvas for " + stem)
                print(stem, item["label"], flush=True)
            return
        if state["mode"] != args.mode:
            state = await call(user, "user_mode", mode=args.mode)
        assert state["mode"] == args.mode and not state["running"]
        if args.parallel_design is not None:
            state = await call(user, "user_parallel_design", enabled=args.parallel_design)
            assert state["parallel_design"] == args.parallel_design
        key = {"project": state["project"], "branch": "main"}
        print("Project", key["project"], args.mode, flush=True)
        for index, text in enumerate(args.messages, 1):
            stem = args.prefix + str(index)
            params = {"text": text}
            if state.get("question"):
                chat = await call(client, "project_chat_read", request=key)
                params["answer"] = chat["questions"][0]["prompt"]
            already_visible = state.get("visibleCAD")
            first_cad = None
            start = time.monotonic()
            state = await call(user, "user_message", **params)
            assert state["running"], state
            events = []
            while True:
                await asyncio.sleep(0.8)
                state = await call(user, "user_view")
                elapsed = round(time.monotonic() - start, 2)
                if not already_visible and first_cad is None and state.get("visibleCAD"):
                    frame = stem + "-first"
                    await call(user, "user_view", capture=frame)
                    if (folder / (frame + "-cad.png")).exists():
                        first_cad = round(time.monotonic() - start, 3)
                status = {
                    k: state.get(k)
                    for k in (
                        "status",
                        "completed",
                        "failed",
                        "linked",
                        "options",
                        "panel",
                        "visuals",
                        "visibleCAD",
                    )
                }
                if not events or events[-1]["state"] != status:
                    events.append({"after": elapsed, "state": status})
                    print(stem, elapsed, status, flush=True)
                if not state["running"]:
                    break
                if elapsed > 1560:
                    raise TimeoutError(stem)
            await asyncio.sleep(1.2)
            await call(user, "user_view", capture=stem)
            chat = await call(client, "project_chat_read", request={**key, "limit": 100})
            progress = await call(client, "project_chat_progress", request=key)
            workflow = await call(client, "workflow_read", request=key)
            report = {
                "mode": args.mode,
                "text": text,
                "elapsed": elapsed,
                "parallel_design": state.get("parallel_design"),
                "first_visible_cad_s": first_cad,
                "events": events,
                "end": state,
                "chat": chat,
                "workflow": workflow,
                "progress": progress,
            }
            (folder / (stem + ".json")).write_text(json.dumps(report, indent=2))
            print(stem, elapsed, state.get("question"), state.get("error"), flush=True)
            if state.get("error"):
                raise RuntimeError(state["error"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("mode", choices=["agent", "guided"])
    parser.add_argument("messages", nargs="*")
    parser.add_argument("--parallel-design", action=argparse.BooleanOptionalAction)
    parser.add_argument("--gallery", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--prefix", default="turn-")
    asyncio.run(run(parser.parse_args()))

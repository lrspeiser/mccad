"""Opt-in five-project first-turn benchmark. Uses the signed-in account and live web.

From the repo, run with the Python environment that has the mcp package:
  python desktop/tests/research_cases_mcp.py --live --output /tmp/new-research-test

Only the everyday message is sent. Keep expected findings external to the agent.
The output contains local project workspaces and transcripts. Do not commit it.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
CASES = {
    "lift": "My folding iPhone sits too low to charge in my Tesla Model Y. Can you make something to lift it a little?",
    "opener": "I have a hard time getting a can opener to grab the rim. I want something I can put on top and turn without squeezing so hard.",
    "robot": "I want to build an FRC robot for the 2025 season.",
    "case": "Can you make a case for my Raspberry Pi 5 with the official Active Cooler? I still want to be able to plug everything in.",
    "rain": "I'd like to catch rain from my downspout to water the garden without making a puddle next to the house.",
}
FIELDS = (
    "running",
    "findings",
    "decisions",
    "referenceImages",
    "missingImages",
    "messages",
    "question",
    "error",
    "project",
    "mode",
    "turn",
    "options",
    "visibleCAD",
)


async def call(client, tool, **params):
    response = await client.call_tool(tool, params)
    if response.isError:
        raise RuntimeError(response.content[0].text[:240])
    result = response.structuredContent or json.loads(response.content[0].text)
    if result.get("rejected"):
        raise RuntimeError(result["rejected"])
    return result


async def capture(user, engine, root, text):
    view = await call(user, "user_view")
    if view["running"] or view["messages"] or view["mode"] != "agent":
        raise RuntimeError("Expected a fresh idle Agent conversation")
    start = time.monotonic()
    await call(user, "user_message", text=text)
    events, previous = [], None
    while True:
        view = await call(user, "user_view")
        state = {k: view.get(k) for k in FIELDS}
        if state != previous:
            previous = state
            events.append({"seconds": round(time.monotonic() - start, 2), **state})
            (root / "events.json").write_text(json.dumps(events, indent=2))
        if view.get("error"):
            raise RuntimeError(view["error"])
        if not view["running"]:
            break
        await asyncio.sleep(1.6)
    key = {"project": view["project"], "branch": "main"}
    chat = await call(
        engine, "project_chat_read", request=dict(**key, include_activity=True, limit=100)
    )
    if [row["text"] for row in chat["messages"] if row["role"] == "user"] != [text]:
        raise RuntimeError("First-turn transcript changed")
    doc = await call(engine, "workflow_read", request=key)
    result = {"chat": chat, "doc": doc, "end": view, "events": events}
    (root / "result.json").write_text(json.dumps(result, ensure_ascii=False))
    return {
        "first_choice_s": next((e["seconds"] for e in events if e["decisions"]), None),
        "turn_s": events[-1]["seconds"],
        "findings": view["findings"],
        "brief_saved": bool(doc.get("notes")),
        "visible_cad": view["visibleCAD"],
    }


async def run_case(app, out, name):
    root = out / name
    root.mkdir()
    binary = app / "Contents/MacOS/McCAD"
    (root / "test").symlink_to(out / "host/test")
    (root / "Engine").symlink_to(app / "Contents/Resources/Engine")
    env = {"OUTPACE_COMPONENT_CACHE": str(out / "components")}
    native = StdioServerParameters(
        command=sys.executable,
        args=[str(HERE / "native_user_mcp.py"), str(root), str(app)],
        env=env,
    )
    backend = StdioServerParameters(
        command=str(binary),
        args=["--mcp"],
        env={**env, "MCCAD_OUT": str(root / "workspace"), "MCCAD_STUDIO_DIR": str(root / "studio")},
    )
    async with (
        asyncio.timeout(1800),
        stdio_client(native, errlog=sys.stderr) as io,
        ClientSession(*io) as user,
        stdio_client(backend, errlog=sys.stderr) as rpc,
        ClientSession(*rpc) as engine,
    ):
        await user.initialize()
        await engine.initialize()
        return await capture(user, engine, root, CASES[name])


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--live", required=True, action="store_true", help="Use live subscription and search"
    )
    p.add_argument("--app", type=Path, default=Path("/Applications/Outpace.app"))
    p.add_argument("--output", required=True, type=Path, help="A new private directory")
    p.add_argument("--case", choices=CASES, action="append", dest="cases")
    args = p.parse_args()
    os.umask(0o077)
    out = args.output.resolve()
    out.mkdir(parents=True)
    app = args.app.resolve(strict=True)
    await asyncio.to_thread(
        subprocess.run, ["bash", HERE.parent / "prepare-user-mcp.sh", app, out / "host"], check=True
    )
    results = {}
    for name in dict.fromkeys(args.cases or CASES):
        results[name] = await run_case(app, out, name)
        print(name, results[name], flush=True)
        (out / "summary.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())

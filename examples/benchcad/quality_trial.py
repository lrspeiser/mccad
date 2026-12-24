"""Private T2 comparison. Run from a fresh lab, never from a shared MCP service."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal

from cad_tools import HERE, SECONDS
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from run import TEXT
from trial import prepare_turn

from mccad.client_chat import command, response
from mccad.model_quality import selection
from mccad.studio.providers import launch

PROVIDERS = ("codex", "claude", "gemini")
TOOLS = ["source_drawing", "run_python", "inspect_cad", "compare_drawing"]
ATTACHMENT = (
    "\nFirst call source_drawing once to see the supplied drawing. This attachment "
    "does not count against your CAD calls. The BOM is in bom.json. Use the "
    "provided MCP tools only. Do not seek or use any reference answer."
)


def read_result(provider, folder):
    usage, reply, actual, cost = None, None, set(), None
    for line in (folder / "events.jsonl").open():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if provider == "codex":
            if event.get("type") == "turn.completed":
                usage = event.get("usage")
            if (
                event.get("type") == "item.completed"
                and event["item"].get("type") == "agent_message"
            ):
                reply = event["item"]["text"]
        else:
            if (
                provider == "claude"
                and event.get("type") == "assistant"
                and (model := event.get("message", {}).get("model"))
            ):
                actual.add(model)
            # A deadline can yield a terminal usage report without a response.
            if (provider == "claude" and event.get("type") == "result") or (
                provider == "gemini" and event.get("event") == "result"
            ):
                result_data = event if provider == "claude" else event["result"]
                usage = result_data.get("usage")
                cost = result_data.get("total_cost_usd")
            if result := response(provider, event):
                reply = result
    return {
        "usage": usage,
        "reply": reply,
        "reported_models": sorted(actual),
        "client_cost_usd": cost,
    }


def turn(src, folder, text, provider):
    selected = selection(provider, "best")
    spec, prompt, env, config = prepare_turn(src, folder, "outpace", text)
    if spec["images"] != ["drawing.png"] or not (folder / "source/bom.json").exists():
        raise ValueError("Expected a single-sheet T2 assembly")
    (folder / "attach-drawing").touch()
    from blind_trial import attach

    prompt += ATTACHMENT + attach(src, folder, provider)
    (folder / "prompt.txt").write_text(prompt)
    client = folder / "client"
    client.mkdir()
    if provider == "codex":
        cmd = launch("gpt", selected.model, config, client, env, effort=selected.effort)
    else:
        cmd = command(provider, client, config, TOOLS, quality="best")
    if provider == "gemini":
        prompt = (
            json.dumps(
                {"event": "user", "message": {"content": [{"type": "text", "text": prompt}]}}
            )
            + "\n"
        )
    (folder / "command.json").write_text(json.dumps(cmd))
    meta = {
        "arm": "outpace",
        "provider": provider,
        "case": src.name,
        "model": selected.model,
        "effort": selected.effort,
        "clock": time.monotonic(),
        "time": time.time(),
    }
    (folder / "start.json").write_text(json.dumps(meta))
    timeout = False
    with (folder / "stderr").open("w") as err, (folder / "events.jsonl").open("w") as log:
        child = subprocess.Popen(
            cmd,
            cwd=client,
            env=env,
            stdout=log,
            stderr=err,
            stdin=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            child.communicate(prompt, timeout=SECONDS)
        except subprocess.TimeoutExpired:
            timeout = True
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
    elapsed = round(time.monotonic() - meta["clock"], 2)
    latest = folder / "latest"
    data = {
        **meta,
        **read_result(provider, folder),
        "answer": latest.read_text() if latest.exists() else None,
        "timeout": timeout,
        "seconds": elapsed,
        "returncode": child.returncode,
        "drawing": (folder / "drawing-read").exists(),
    }
    tmp = folder / "result.tmp"
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(folder / "result.json")
    return data


def serve(src, dest):
    server = FastMCP("Outpace isolated assembly chat")

    @server.tool()
    def cad_chat(text: str, provider: Literal["codex", "claude", "gemini"]) -> dict:
        """Send an assembly design request to the specified provider with Best quality."""
        return turn(src, dest, text, provider)

    server.run()


async def one(source, folder, provider):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", str(HERE / "quality_trial.py"), "serve", str(source), str(folder)],
        env={"PYTHONPATH": os.environ["PYTHONPATH"], "PATH": os.environ["PATH"]},
    )
    async with stdio_client(params) as (r, w), ClientSession(r, w) as client:
        await client.initialize()
        start = time.monotonic()
        result = await client.call_tool("cad_chat", {"text": TEXT, "provider": provider})
        if result.isError:
            raise RuntimeError(str(result.content)[:400])
        data = result.structuredContent or json.loads(result.content[0].text)
        (folder / "chat.json").write_text(
            json.dumps({"seconds": time.monotonic() - start, "text": TEXT, "result": data})
        )
        print(
            source.name, provider, data["seconds"], data["answer"], data["returncode"], flush=True
        )


async def main(cases, providers):
    root = Path.cwd()
    if root == HERE.parents[1] or HERE.parents[1] in root.parents:
        raise ValueError("Use a private folder outside the repository")
    sem = asyncio.Semaphore(int(os.getenv("TRIALS", "6")))

    async def run(name, provider):
        async with sem:
            dest = root / "runs" / name / provider
            if not dest.exists():
                await one((root / "staged" / name).resolve(), dest, provider)

    results = await asyncio.gather(
        *(run(f"T2-case{case:03d}", p) for case in cases for p in providers), return_exceptions=True
    )
    for result in results:
        if isinstance(result, Exception):
            raise result


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["serve"]:
        serve(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        asyncio.run(main([int(x) for x in sys.argv[1:]] or range(1, 6), PROVIDERS))

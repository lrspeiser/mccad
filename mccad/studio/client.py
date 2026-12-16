"""The desktop and test user use this identical stdio MCP client."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def connection():
    app = os.getenv("MCCAD_EXECUTABLE")
    env = os.environ.copy()
    if not app:
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    config = StdioServerParameters(
        command=app or sys.executable, args=["--mcp"] if app else ["-m", "mccad.mcp"], env=env
    )
    return stdio_client(config)


async def feed():
    async with connection() as streams, ClientSession(*streams) as c:
        await c.initialize()
        while line := await asyncio.to_thread(sys.stdin.readline):
            packet = json.loads(line) if line.startswith("{") else {"thread": line.strip()}
            if "request" in packet:
                r = await c.call_tool(
                    "studio_chat", {"request": {**packet["request"], "thread": packet["thread"]}}
                )
            else:
                r = await c.call_tool("studio_history", {"thread": packet["thread"]})
            data = {"error": r.content[0].text} if r.isError else r.structuredContent
            print(json.dumps(data, ensure_ascii=False), flush=True)


async def call(name, body):
    async with connection() as streams, ClientSession(*streams) as c:
        await c.initialize()
        response = await c.call_tool(name, body)
        if response.isError:
            raise ValueError(response.content[0].text)
        return response.structuredContent


def main():
    p = argparse.ArgumentParser()
    p.add_argument("thread")
    p.add_argument(
        "provider",
        choices=[
            "gpt",
            "claude",
            "gemini",
            "history",
            "feed",
            "cancel",
            "unqueue",
            "retry",
            "restore",
        ],
    )
    p.add_argument("--restore", type=int, default=0)
    p.add_argument("--packet", action="store_true")
    a = p.parse_args()
    body = {"thread": a.thread}
    if a.provider == "feed":
        return asyncio.run(feed())
    if a.provider == "history":
        name = "studio_history"
    elif a.provider in ("restore", "cancel", "retry", "unqueue"):
        name = "studio_control"
        body.update(action=a.provider, revision=a.restore)
    else:
        name = "studio_chat"
        content = json.load(sys.stdin) if a.packet else {"text": sys.stdin.read().strip()}
        body = {"request": {**content, "provider": a.provider, **body}}
    try:
        response = asyncio.run(call(name, body))
    except ExceptionGroup as exc:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        response = {"error": str(exc)[:380]}
    print(json.dumps(response, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Exercise the Mac history encoder, real MCP tool and Mac workflow reader together."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def run(root, client):
    home = root / client
    home.mkdir()
    env = {"MCCAD_OUT": str(home)}
    exe = root / "test"
    project, branch, ticket = (
        subprocess.check_output([exe, client], env={**os.environ, **env}, text=True).strip().split()
    )
    asyncio.run(exchange(env, project, branch, ticket, client))
    subprocess.run([exe, "check"], env={**os.environ, **env}, check=True)


async def exchange(env, project, branch, ticket, client):
    params = StdioServerParameters(command=sys.executable, args=["-m", "mccad.mcp"], env=env)
    async with stdio_client(params) as io, ClientSession(*io) as session:
        await session.initialize()
        request = {"project": project, "branch": branch, "id": ticket}

        async def handoff(**kw):
            return await session.call_tool("project_handoff", {"request": request | kw})

        assert (await handoff(project="other")).isError
        result = await handoff()
        assert not result.isError, result.content
        data = result.structuredContent
        assert data["client"] == client and data["task"].count("👀") == 640
        answer = await handoff(reply="The bracket has two holes.")
        assert not answer.isError and answer.structuredContent["status"] == "posted"
        assert (await handoff(reply="different")).isError
        assert "task" not in (await handoff()).structuredContent


for label in ["Codex", "Claude Code"]:
    run(Path(sys.argv[1]), label)

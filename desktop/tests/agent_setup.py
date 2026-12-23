"""Exercise the distributed app's three real CLI registrations in disposable homes.

No account sign-in or LLM request. Run from a checkout with the MCP Python client,
Codex, Claude Code and Antigravity CLI installed. Missing clients fail the test.
"""

import argparse
import asyncio
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import tomllib
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import Implementation


async def probe(config, workspace, provider):
    server = StdioServerParameters(
        command=config["command"],
        args=config["args"],
        env={"MCCAD_OUT": str(workspace)},
    )
    identities = {
        "codex": "codex-mcp-client",
        "claude": "claude-code",
        "gemini": "antigravity-client",
    }
    identity = Implementation(name=identities[provider], version="test")
    async with (
        stdio_client(server) as streams,
        ClientSession(*streams, client_info=identity) as client,
    ):
        await client.initialize()
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert {"viewer_context", "design_synthesize", "project_chat_read"} <= names
        result = await client.call_tool("viewer_context", {"request": {}})
        assert not result.isError and result.structuredContent["viewer_open"] is False
        desktop = workspace / "desktop"
        request = desktop / "connection-request.json"
        code = "ab1234567890"
        request.write_text(
            json.dumps({"client": provider, "code": code, "expires": time.time() + 90})
        )
        verified = await client.call_tool("outpace_connect", {"code": code})
        # The Mac client requires a structured result. Plain text would leave setup stuck.
        assert not verified.isError and verified.structuredContent["connected"] is True
        assert verified.structuredContent["client"] == provider
        assert json.loads((desktop / f"connection-{code}.json").read_bytes()) == {
            "client": provider,
            "code": code,
        }
        request.unlink()
        assert (await client.call_tool("outpace_connect", {"code": code})).isError
        return len(names)


async def check(app, root):
    binary = app.resolve(strict=True) / "Contents/MacOS/McCAD"
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
    for client, program in (("codex", "codex"), ("claude", "claude"), ("gemini", "agy")):
        home = root / client
        home.mkdir()
        codex = home / ".codex"
        claude = home / ".claude"
        codex.mkdir()
        claude.mkdir()
        env.update(HOME=str(home), CODEX_HOME=str(codex), CLAUDE_CONFIG_DIR=str(claude))

        def run(*args, home=home):
            return subprocess.check_output(args, env=env, cwd=home, text=True, timeout=45).strip()

        assert shutil.which(program), f"Missing {program}"
        version = run(program, "--version")
        command = shlex.split(run(binary, "--mcp-config", client))
        assert command[0] == program and command[-3:] == ["--", str(binary), "--mcp"]
        assert "add" in command and "outpace" in command
        run(*command)
        if client == "codex":
            data = tomllib.loads((codex / "config.toml").read_text())["mcp_servers"]
        else:
            path = (
                claude / ".claude.json"
                if client == "claude"
                else home / ".gemini/config/mcp_config.json"
            )
            data = json.loads(path.read_bytes())["mcpServers"]
        server = data["outpace"]
        assert server["command"] == str(binary) and server["args"] == ["--mcp"]
        count = await probe(server, home / "Workspace", client)
        print(client, version, count, "tools, viewer_context OK", flush=True)
    workspace = root / "separate user's workspace"
    env["MCCAD_OUT"] = str(workspace)
    cmd = shlex.split(run(binary, "--mcp-config", "codex"))
    assert cmd[-4:] == ["/usr/bin/env", f"MCCAD_OUT={workspace}", str(binary), "--mcp"]
    config = json.loads(run(binary, "--mcp-config"))["mcpServers"]["mccad"]
    assert config["env"]["MCCAD_OUT"] == str(workspace)
    print("Quoted workspace and original JSON OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="Outpace set up ") as temp:
        asyncio.run(check(args.app, Path(temp).resolve()))

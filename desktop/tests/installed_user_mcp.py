"""One-shot, test-only MCP user for the installed Outpace window.

Run with a compiled InstalledChat.swift, project, branch, run and a UTF-8 file
containing the single approved prompt. Omit the file for read-only inspection.
"""

import asyncio
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP, Image

server = FastMCP("outpace-installed-test-user")
app = "/Applications/Outpace.app/Contents/MacOS/McCAD"
helper, project, branch, run, *files = sys.argv[1:]
expected = f"cad-chat-send/{project}/{branch}/design/{run}"
text = Path(files[0]).read_text().strip() if files else ""
# Reruns must be explicitly pinned to the exact pre-test transcript. This
# acknowledgement is invalid after the first submission or any other change.
repeat_at = files[1] if len(files) == 2 else None
used = False
sent_window = None


async def controls(*args, message=""):
    process = await asyncio.create_subprocess_exec(
        helper,
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    output, errors = await process.communicate(message.encode())
    if process.returncode:
        raise ValueError(errors.decode()[:300])
    return json.loads(output)


@server.tool()
async def user_view() -> dict:
    """Inspect the installed Outpace chat controls without reading the composer's text."""
    return await controls()


@server.tool()
async def user_capture() -> Image:
    """Capture only the single visible Outpace window, including the current conversation."""
    state = await controls()
    if not state.get("window") or not state.get("empty"):
        raise ValueError(
            "Expected one visible Outpace window, an empty composer and capture access"
        )
    if state.get("queueing") and state["window"] != sent_window:
        raise ValueError("Only capture an in-progress turn started by this test client")
    with tempfile.TemporaryDirectory() as folder:
        png = Path(folder) / "view.png"
        proc = await asyncio.create_subprocess_exec(
            "/usr/sbin/screencapture", "-x", "-o", "-l", str(state["window"]), str(png)
        )
        if await proc.wait() != 0:
            raise ValueError("Unable to capture Outpace")
        return Image(data=png.read_bytes(), format="png")


if text:

    @server.tool()
    async def user_show() -> dict:
        """Bring the pinned, idle Outpace design to the front when hidden by Stage Manager."""
        return await controls("--show", expected)

    @server.tool()
    async def user_send() -> dict:
        """Press Send once for the prompt and Design version fixed at startup."""
        global used, sent_window
        if used:
            raise ValueError("This test prompt has already been attempted.")
        used = True
        params = StdioServerParameters(command=app, args=["--mcp"])
        async with stdio_client(params) as io, ClientSession(*io) as backend:
            await backend.initialize()

            async def read(tool, **args):
                result = await backend.call_tool(tool, {"request": args})
                if result.isError:
                    raise ValueError("Unable to verify the installed project")
                return result.structuredContent or json.loads(result.content[0].text)

            chat = await read("project_chat_read", project=project, branch=branch, limit=100)
            files_view = await read("viewer_files")
            view = await read("viewer_context")
            rows = chat.get("messages", [])
            fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
            duplicate = any(m.get("role") == "user" and m.get("text") == text for m in rows)
            if (
                not chat.get("found")
                or chat.get("queued_count")
                or chat.get("questions")
                or chat.get("next_offset") is not None
                or (duplicate and repeat_at is None)
                or (repeat_at is not None and fingerprint != repeat_at)
                or files_view["library"].get("active") != f"design/{project}/{branch}"
                or view.get("run") != run
                or not view.get("viewer_open")
                or view.get("viewport", {}).get("panel") not in (None, "design")
            ):
                raise ValueError("Check the project, preview, active topic or previous prompt.")
            window = (await controls()).get("window")
            receipt = await controls(expected, message=text)
            sent_window = window
            return receipt


server.run(transport="stdio")

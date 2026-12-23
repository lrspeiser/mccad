"""Mirror structured, project-scoped MCP progress into Outpace's existing chat UI."""

import json
import os
import time
from uuid import uuid4

from mcp.server.fastmcp import FastMCP, Image


class ChatServer(FastMCP):
    async def call_tool(self, name, arguments):
        from .chat_tools import turn_path

        turn = os.getenv("OUTPACE_CHAT_EVENTS")
        if not turn:
            return await super().call_tool(name, arguments)
        from .chat_agent import DISCOVERY_LABELS, LABELS, PLACEMENT_LABELS, report_tool

        path = turn_path(turn) / "client-events"
        path.mkdir(exist_ok=True)
        call = uuid4().hex

        def record(event, **payload):
            temp = path / (uuid4().hex + ".tmp")
            temp.write_text(json.dumps([{"event": event, **payload}], allow_nan=False))
            temp.replace(path / f"{time.monotonic_ns()}-{call}.json")

        record("tool_start", tool=name, call_id=call)
        record(
            "status",
            text=(LABELS | DISCOVERY_LABELS | PLACEMENT_LABELS).get(name, "Checking the design"),
        )
        try:
            result = await super().call_tool(name, arguments)
        except Exception:
            record("tool_finish", tool=name, call_id=call, outcome="failed")
            raise
        record("tool_finish", tool=name, call_id=call, outcome="completed")
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
            report_tool(name, result[1], record)
        return result


def add_images(server, path):
    file = path / "client-images.json"
    if not file.exists():
        return
    images = json.loads(file.read_bytes())

    @server.tool()
    def view_reference(index: int) -> Image:
        """Look at an attached drawing or markup. Use the numbered image index in this turn."""
        if index < 1 or index > len(images):
            raise ValueError("Choose an image attached to the current request.")
        return Image(path=images[index - 1])

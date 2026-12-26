"""An isolated test user's input for native Outpace. All design operations go through the app."""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

server = FastMCP("Outpace test user")
host = None
lock = asyncio.Lock()


async def packet(**args):
    global host
    async with lock:
        if host is None:
            root = Path(sys.argv[1]).resolve()
            app = Path(sys.argv[2]).resolve()
            env = {
                **os.environ,
                "MCCAD_OUT": str(root / "workspace"),
                "MCCAD_STUDIO_DIR": str(root / "studio"),
                "OUTPACE_TEST_EXECUTABLE": str(app / "Contents/MacOS/McCAD"),
            }
            host = await asyncio.create_subprocess_exec(
                str(root / "test"),
                "--test-user",
                str(root),
                *(["--attachments-only"] if "--attachments-only" in sys.argv[3:] else []),
                *(["-outpaceAutomaticSimulators","YES"] if "--allow-verified-simulators" in sys.argv[3:] else []),
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                limit=2**20,
            )
        host.stdin.write((json.dumps(args) + "\n").encode())
        await host.stdin.drain()
        while line := await host.stdout.readline():
            if line.startswith(b"OUTPACE_REPLY "):
                return json.loads(line.split(b" ", 1)[1])
        raise RuntimeError("Outpace test window closed")


@server.tool()
async def user_attach_telemetry() -> dict:
    """Use the native STEP attachment action with 4–16 CSVs or WPILOGs in power-runs, or calibration.wpilog and holdout.wpilog for pair replay."""
    return await packet(attach_telemetry=True)


@server.tool()
async def user_import_step(filename: str) -> dict:
    """Import a STEP file staged in this isolated workspace with the desktop file-open handler."""
    return await packet(import_step=filename)


@server.tool()
async def user_record(folder: str = "") -> dict:
    """Record native frames in a fresh folder under the test root. Empty folder stops recording."""
    return await packet(record=folder)


@server.tool()
async def user_point(x: float, y: float) -> dict:
    """Move the recorded pointer within this test window without clicking."""
    return await packet(point_x=x, point_y=y)


@server.tool()
async def user_new_design() -> dict:
    """Choose File > New Project in the isolated native app."""
    return await packet(new_design=True)


@server.tool()
async def user_type(text: str) -> dict:
    """Enter text in the visible, empty native CAD Chat composer without sending."""
    return await packet(typing=text)


@server.tool()
async def user_return() -> dict:
    """Press Return in the visible composer, consuming one real model turn."""
    return await packet(**{"return": True})


@server.tool()
async def user_preview(run: str, capture: str) -> dict:
    """Use View in the current chat to inspect a saved CAD checkpoint or option."""
    return await packet(preview=run, capture=capture)


@server.tool()
async def user_reveal_visual(kind: Literal["drawing", "comparison"]) -> dict:
    """Scroll the current chat to its latest matching inline illustration or comparison."""
    return await packet(reveal_visual=kind)


@server.tool()
async def user_visual(capture: str, x: float | None = None, y: float | None = None) -> dict:
    """Open and capture the latest interactive illustration in its own Outpace window."""
    return await packet(visual=capture, visual_x=x, visual_y=y)


@server.tool()
async def user_mode(mode: Literal["agent", "guided"]) -> dict:
    """Select the same conversation mode as the native chat control."""
    return await packet(mode=mode)


@server.tool()
async def user_quality(
    quality: Literal["auto", "fast", "balanced", "best", "client", "economy", "includedMax"],
    engine: Literal["codex", "claude", "gemini"] | None = None,
) -> dict:
    """Choose a quality preset and optional connected provider in the isolated chat."""
    return await packet(quality=quality, engine=engine)


@server.tool()
async def user_parallel_design(enabled: bool) -> dict:
    """Choose whether the current Agent project permits parallel design."""
    return await packet(parallel_design=enabled)


@server.tool()
async def user_message(text: str, answer: str | None = None) -> dict:
    """Type a user message in CAD Chat or answer the exact pending question."""
    return await packet(text=text, answer=answer)


@server.tool()
async def user_advance(project: str, version: int, action: Literal["concepts", "draft"]) -> dict:
    """Press Show options now or confirm Yes in Design on the named review version."""
    return await packet(advance=action, project=project, version=version)


@server.tool()
async def user_design_name(name: str) -> dict:
    """Type into the focused, empty name field in Design chat or the new design sheet."""
    return await packet(design_name=name)


@server.tool()
async def user_copy_transcript() -> dict:
    """Select all and copy in the native transcript. Return only a private clipboard digest."""
    return await packet(select_chat=True)


@server.tool()
async def user_pick(x: float, y: float) -> dict:
    """Click the Parts canvas with normalized coordinates from the top left."""
    return await packet(pick_x=x, pick_y=y)


@server.tool()
async def user_open(project: str, branch: str = "main") -> dict:
    """Open an existing Files project in the isolated test window and select Parts."""
    return await packet(open=project, branch=branch)


@server.tool()
async def user_sketch_note(text: str) -> dict:
    """Type into the focused empty Drawing note. Does not submit or change the chat composer."""
    return await packet(sketch_note=text)


@server.tool()
async def user_drag(points: list[list[float]]) -> dict:
    """Drag the left mouse along 2–180 [x,y] points in the current test window or sheet. For CAD orbit or freehand markup. Never moves the system pointer."""
    if not 2 <= len(points) <= 180 or any(len(pair) != 2 for pair in points):
        raise ValueError("Provide 2 to 180 coordinate pairs")
    return await packet(drag=points)


@server.tool()
async def user_click(x: float, y: float) -> dict:
    """Click inside the current sheet or 1420 × 925 test window in points from its top left."""
    return await packet(click_x=x, click_y=y)


@server.tool()
async def user_follow_source(source_id: str, page: int, link_title: str | None = None) -> dict:
    """Follow an existing local PDF citation in the visible chat. Return the opened page and close the reader."""
    return await packet(source_id=source_id, source_page=page, link_title=link_title)


@server.tool()
async def user_view(capture: str | None = None, show: bool = False) -> dict:
    """Get native UI status and optionally capture the app canvas in the test folder."""
    return await packet(capture=capture, show=show)


if __name__ == "__main__":
    server.run()

"""Opt-in paid live test. From MCP into the same chat entry point used by the Mac composer."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def share(binary, workspace, project):
    server = StdioServerParameters(
        command=str(binary), args=["--mcp"], env={"MCCAD_OUT": str(workspace)}
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        update = {
            "project": project,
            "id": "mount-setup",
            "kind": "request",
            "text": "Use an 80 mm wide by 45 mm deep aluminum plate, 8 mm thick with one centered 6 mm through hole.",
        }
        result = await client.call_tool("workflow_activity_append", {"request": update})
        if result.isError:
            raise RuntimeError("Could not save the external project request.")


def trial(binary, workspace, provider):
    project = "mount-study"
    asyncio.run(share(binary, workspace, project))
    request = {
        "action": "prompt",
        "turn": uuid4().hex,
        "context": {"project": project},
        "provider": provider,
        "research": False,
        "text": "Use the plate dimensions from the shared project request. Call plate_preview to show exactly one CAD preview. Reply in one sentence with the four dimensions. Do not apply it or ask a question.",
    }
    if provider == "codex":
        request["model"] = "gpt-6.1-terra"
    start = time.monotonic()
    proc = subprocess.run(
        [binary, "--chat"],
        check=False,
        input=json.dumps(request) + "\n",
        text=True,
        capture_output=True,
        env={**os.environ, "MCCAD_OUT": str(workspace)},
        timeout=300,
    )
    seconds = round(time.monotonic() - start, 1)
    rows = [json.loads(line) for line in proc.stdout.splitlines() if line]
    files = list(workspace.glob("v2/*/assembly.step"))
    if proc.returncode or not any(r["event"] == "option" for r in rows) or len(files) != 1:
        raise RuntimeError(f"{provider} did not return exactly one CAD preview.")
    steps = [r["tool"] for r in rows if r["event"] == "tool_finish"]
    normalized = re.sub(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", b"", files[0].read_bytes())
    return {
        "provider": provider,
        "seconds": seconds,
        "tools": steps,
        "step_hash": hashlib.sha256(normalized).hexdigest(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument(
        "--live",
        choices=("codex", "claude", "gemini"),
        nargs="+",
        required=True,
        help="Run a live request against each named client. Provider charges and usage limits apply.",
    )
    args = parser.parse_args()
    binary = args.app.resolve(strict=True) / "Contents/MacOS/McCAD"
    hashes = set()
    for provider in args.live:
        with tempfile.TemporaryDirectory(prefix="outpace-trial-") as tmp:
            result = trial(binary, Path(tmp), provider)
            hashes.add(result["step_hash"])
            print(json.dumps(result), flush=True)
    if len(hashes) != 1:
        raise SystemExit("The STEP files differ. Inspect the designs before claiming equivalence.")

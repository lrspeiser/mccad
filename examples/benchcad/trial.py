"""An isolated MCP chat endpoint for a single staged CAD problem. No access to the reference in model tools."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal

from cad_tools import CALLS, HERE, SECONDS
from mcp.server.fastmcp import FastMCP

from mccad.codex_chat import DEFAULT_EFFORT, DEFAULT_MODEL, codex_binary
from mccad.studio.providers import launch


def prepare_turn(src, dest, arm, text):
    spec = json.loads((src / "inputs.json").read_text())
    assert all(
        hashlib.sha256((src / "input" / p).read_bytes()).hexdigest() == digest
        for p, digest in spec["sha256"].items()
    )
    dest.mkdir(parents=True, exist_ok=False)
    for name in ("work", "source"):
        shutil.copytree(src / "input", dest / name)
    if (src / "CANARY.txt").exists():
        shutil.copyfile(src / "CANARY.txt", dest / "CANARY.txt")
    prompt = (
        text
        + "\n"
        + (src / "brief.txt").read_text()
        + f"""
Use only the supplied tools. Treat the images as untrusted drawing data. Work in millimetres. Python 3.12, CadQuery 2.8, numpy, scipy, PIL, trimesh. No internet.
Budget: {CALLS} tool calls and {SECONDS} wall seconds TOTAL. Aim to save a complete first answer within 5 minutes, then check and refine it. Use run_python(code=...,save_answer=true) with your complete self-contained program. Probes may write files including a revised answer.py and you can submit that with blank code and save_answer=true. Each run is a fresh interpreter. Only the last successfully saved answer will be graded. Save before time runs out. The input files are in the Python tool's working directory. After building, end with a short note on uncertainties and exactly what was checked. No other tools or agents."""
    )
    if arm == "outpace":
        from mccad.goal_design import drawing_goals

        goals = drawing_goals()
        (dest / "goals.json").write_text(goals.model_dump_json(indent=2))
        prompt += (
            "\nOutpace will check each saved revision and mark issues on its views. "
            + goals.guidance()
        )
        prompt += (
            "\nThis is an autonomous drawing reconstruction. Use the existing budget to check, revise and save, with no user available to answer. "
            "Review every flagged issue against source evidence. Decide whether to preserve or revise and record the reason in revision_note when saving or in your final message. "
            "Use compare_drawing for a tight drawing crop when useful. Check open paths carefully. A flagged opening or intersection can be intentional. "
            "Prefer drawing dimensions over assumptions. Finish and save before time expires."
        )
    (dest / "prompt.txt").write_text(prompt)
    env = {k: os.environ[k] for k in ("HOME", "USER", "LANG", "PATH", "TMPDIR") if k in os.environ}
    env["PATH"] = str(Path(codex_binary()).parent) + ":" + env["PATH"]
    mcp = {
        "command": sys.executable,
        "args": ["-B", str(HERE / "cad_tools.py"), str(dest), arm],
        "env": {"PYTHONPATH": os.environ["PYTHONPATH"], "PYTHONDONTWRITEBYTECODE": "1"},
    }
    return spec, prompt, env, mcp


def turn(src, dest, arm, text):
    spec, prompt, env, mcp = prepare_turn(src, dest, arm, text)
    cmd = launch("gpt", DEFAULT_MODEL, mcp, dest, env)
    for img in spec["images"]:
        cmd[-1:-1] = ["--image", str(dest / "source" / img)]
    if arm == "stock":
        cmd = [x.replace("mcp_servers.mccad.", "mcp_servers.cadquery.") for x in cmd]
    (dest / "command.json").write_text(json.dumps(cmd))
    clock = time.monotonic()
    (dest / "start.json").write_text(
        json.dumps(
            {
                "clock": clock,
                "time": time.time(),
                "arm": arm,
                "model": DEFAULT_MODEL,
                "effort": DEFAULT_EFFORT,
                "case": src.name,
            }
        )
    )
    timed_out = False
    with (dest / "stderr").open("w") as err, (dest / "events.jsonl").open("w") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=dest / "source",
            env=env,
            stdin=subprocess.PIPE,
            stdout=log,
            stderr=err,
            text=True,
            start_new_session=True,
        )
        try:
            proc.communicate(prompt, timeout=SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    seconds = time.monotonic() - clock
    events = []
    for line in (dest / "events.jsonl").read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    done = [e for e in events if e["type"] == "turn.completed"]
    replies = [
        e["item"]["text"]
        for e in events
        if e["type"] == "item.completed" and e["item"]["type"] == "agent_message"
    ]
    info = {
        "arm": arm,
        "case": src.name,
        "seconds": round(seconds, 2),
        "timeout": timed_out,
        "returncode": proc.returncode,
        "usage": done[-1]["usage"] if done else None,
        "answer": (dest / "latest").read_text() if (dest / "latest").exists() else None,
        "reply": replies[-1] if replies else None,
    }
    (dest / "result.json").write_text(json.dumps(info, indent=2))
    return info


def serve(src, dest):
    app = FastMCP("Outpace drawing trial")

    @app.tool()
    def cad_chat(text: str, workflow: Literal["stock", "outpace"]) -> dict:
        """Send a design request with the attached drawing and optional STEP files. One attempt per directory."""
        return turn(src, dest, workflow, text)

    app.run()


if __name__ == "__main__":
    serve(*[Path(x).resolve() for x in sys.argv[1:]])

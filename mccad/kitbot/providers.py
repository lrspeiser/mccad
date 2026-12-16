"""Local, opt-in clients. No provider credentials or user CAD in a trial file."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

MODELS = {"gpt": "gpt-6.3-astra", "claude": "claude-opus-5-5"}


def packet(prompt, model, mode, response, seconds, when=None):
    return {
        "model": model,
        "mode": mode,
        "seconds": seconds,
        "utc": when or datetime.now(UTC).isoformat(),
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "response": response,
    }


def invoke(provider, prompt):
    model = MODELS[provider]
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("MCCAD_", "PYTHON", "VIRTUAL_ENV"))
    }
    env["PATH"] = os.pathsep.join(
        [
            env.get("PATH", "/usr/bin:/bin"),
            str(Path.home() / ".local/bin"),
            "/usr/local/bin",
            "/opt/homebrew/bin",
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS",
        ]
    )
    exe = shutil.which("codex" if provider == "gpt" else "claude", path=env["PATH"])
    if not exe:
        raise RuntimeError("Install the provider CLI or import a timed response.")
    if provider == "gpt":
        cmd = [
            exe,
            "exec",
            "--ignore-user-config",
            "--ephemeral",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "-m",
            model,
            "-c",
            'model_reasoning_effort="xhigh"',
            "--json",
            prompt,
        ]
    else:
        cmd = [
            exe,
            "-p",
            "--model",
            model,
            "--effort",
            "high",
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--setting-sources",
            "user",
            "--output-format",
            "json",
            prompt,
        ]
    with tempfile.TemporaryDirectory() as d:
        t = time.monotonic()
        result = subprocess.run(
            cmd,
            env=env,
            cwd=d,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        elapsed = round(time.monotonic() - t, 3)
    if result.returncode:
        raise RuntimeError(f"{provider} unavailable. Check CLI sign-in, version and model access.")
    if provider == "gpt":
        events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        items = [e["item"] for e in events if e["type"] == "item.completed"]
        if any(i["type"] not in ("reasoning", "agent_message") for i in items):
            raise RuntimeError("Invalid trial. External tools used.")
        replies = [
            i["text"]
            for i in items
            if i["type"] == "agent_message" and i.get("phase") in ("final_answer", None)
        ]
        if not replies or events[-1]["type"] != "turn.completed":
            raise RuntimeError("Incomplete run")
        reply = replies[-1]
    else:
        data = json.loads(result.stdout)
        if data.get("is_error") or model not in str(data.get("modelUsage", {})):
            raise RuntimeError("Claude failed or model could not be verified")
        reply = data["result"]
    return packet(
        prompt, model, "CLI · xhigh" if provider == "gpt" else "CLI · High", reply, elapsed
    )


def run(provider, folder, cases):
    from .trials import prompt

    folder.mkdir(exist_ok=True, parents=True)
    for case in cases:
        path = folder / f"{provider}-{case}.json"
        if path.exists():
            raise ValueError("Use a new folder. A trial is already recorded.")
        record = invoke(provider, prompt(case))
        with path.open("x") as f:
            json.dump(record, f, indent=2)
        print(f"{provider} {case} {record['seconds']} s", flush=True)


def record_manual(
    folder, case, provider, model, seconds, response, mode="Manual · elapsed", when=None
):
    from .trials import prompt

    if (
        provider not in MODELS
        or case not in ("intake", "battery", "drive")
        or not 0 < seconds <= 86400
        or not 0 < len(response) <= 20000
    ):
        raise ValueError("Invalid run")
    # Some chat interfaces typeset their quotes in plain paragraphs.
    reply = response.translate(str.maketrans("“”", '""'))
    entry = packet(prompt(case), model, mode, reply, seconds, when)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{provider}-{case}.json").open("x") as f:
        json.dump(entry, f, indent=2, ensure_ascii=False)

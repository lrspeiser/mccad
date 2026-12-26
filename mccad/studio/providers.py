"""Subscription CLI adapters. All three connect to the same isolated Outpace MCP tool surface."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ..codex_chat import DEFAULT_EFFORT, DEFAULT_MODEL
from .exports import launch as start_exports
from .session import MODELS, root, state

TOOLS = ["inspect_cad", "revise_design", "verify_mounts", "export_design"]


def command_for(thread, token):
    app = os.getenv("MCCAD_EXECUTABLE")
    env = {"MCCAD_STUDIO_DIR": str(root()), "PYTHONDONTWRITEBYTECODE": "1"}
    if not app:
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    return {
        "command": app or sys.executable,
        "args": (["--studio-tools"] if app else ["-m", "mccad.studio.tools"]) + [thread, token],
        "env": env,
    }


def launch(provider, model, mcp, cwd, env, *, effort=None):
    name = {"claude": "claude", "gemini": "gemini", "gpt": "codex"}[provider]
    exe = shutil.which(name, path=env["PATH"])
    if not exe:
        raise RuntimeError("Install and sign in to " + name + " to use this model.")
    if provider == "gpt":
        options = {"mcp_servers.mccad." + k: v for k, v in mcp.items() if k != "env"}
        options.update({"mcp_servers.mccad.env." + k: v for k, v in mcp["env"].items()})
        options.update(
            {
                "model_reasoning_effort": effort or (DEFAULT_EFFORT if model == DEFAULT_MODEL else "high"),
                "approval_policy": "never",
                "web_search": "disabled",
                "mcp_servers.mccad.default_tools_approval_mode": "approve",
                "mcp_servers.mccad.required": True,
                "mcp_servers.mccad.tool_timeout_sec": 1200,
                "mcp_servers.mccad.startup_timeout_sec": 90,
            }
        )
        flags = [x for k, v in options.items() for x in ("-c", k + "=" + json.dumps(v))]
        return [
            exe,
            "exec",
            "--ignore-user-config",
            "--ignore-rules",
            "--ephemeral",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "-m",
            model,
            "--json",
            *[
                x
                for k in ("shell_tool", "unified_exec", "apps", "plugins", "multi_agent")
                for x in ("--disable", k)
            ],
            *flags,
            "-",
        ]
    if provider == "claude":
        auth = subprocess.run(
            [exe, "auth", "status", "--json"],
            cwd=cwd,
            env=env,
            capture_output=True,
            timeout=25,
            check=False,
        )
        if auth.returncode or not json.loads(auth.stdout).get("loggedIn"):
            raise RuntimeError(
                "Claude Code is signed out. Run claude auth login and retry. No API fallback."
            )
        return [
            exe,
            "-p",
            "--model",
            model,
            "--effort",
            "high",
            "--tools",
            "",
            "--allowedTools",
            *["mcp__mccad__" + k for k in TOOLS],
            "--strict-mcp-config",
            "--mcp-config",
            json.dumps({"mcpServers": {"mccad": mcp}}),
            "--no-session-persistence",
            "--output-format",
            "json",
        ]
    settings = cwd / ".gemini"
    settings.mkdir()
    (settings / "settings.json").write_text(
        json.dumps(
            {
                "mcpServers": {"mccad": mcp | {"trust": True, "includeTools": TOOLS}},
                "tools": {
                    "exclude": [
                        "run_shell_command",
                        "write_file",
                        "read_file",
                        "read_many_files",
                        "list_directory",
                        "replace",
                        "glob",
                        "search_file_content",
                        "google_web_search",
                        "web_fetch",
                        "save_memory",
                    ]
                },
            }
        )
    )
    return [
        exe,
        "-p",
        "Use only the attached Outpace MCP tools for the supplied brief.",
        "--output-format",
        "json",
        "--allowed-mcp-server-names",
        "mccad",
    ]


def dispatch(thread, token, provider, prompt):
    model = MODELS[provider]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("MCCAD_", "PYTHON", "VIRTUAL_ENV", "CODEX_THREAD", "CODEX_SANDBOX", "CLAUDECODE")
        )
        and k
        not in (
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "GEMINI_API_KEY",
            "OPENAI_API_KEY",
            "GOOGLE_API_KEY",
            "GOOGLE_GENAI_USE_VERTEXAI",
            "GOOGLE_GENAI_USE_GCA",
        )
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
    env["MCP_TOOL_TIMEOUT"] = "1200000"
    with tempfile.TemporaryDirectory() as d:
        cmd = launch(provider, model, command_for(thread, token), Path(d), env)
        start = time.monotonic()
        with subprocess.Popen(
            cmd,
            cwd=d,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            text=True,
        ) as proc:
            while True:
                try:
                    out, _ = proc.communicate(prompt, timeout=0.35)
                    break
                except subprocess.TimeoutExpired:
                    prompt = None
                    snapshot = state(thread)
                    start_exports(thread, snapshot)
                    t = snapshot["turns"][-1]
                    if (
                        t["id"] != token
                        or t["status"] != "running"
                        or time.monotonic() - start > 1800
                    ):
                        os.killpg(proc.pid, signal.SIGTERM)
                        try:
                            proc.wait(3)
                        except subprocess.TimeoutExpired:
                            os.killpg(proc.pid, signal.SIGKILL)
                        raise RuntimeError("Turn stopped or timed out")
        if proc.returncode:
            raise RuntimeError(
                f"{provider} could not finish. Check the CLI sign-in, MCP availability and model quota. No automatic fallback."
            )
    if provider == "gpt":
        events = [json.loads(line) for line in out.splitlines() if line.strip()]
        replies = [
            e["item"]["text"]
            for e in events
            if e["type"] == "item.completed" and e["item"]["type"] == "agent_message"
        ]
        if not replies or events[-1]["type"] != "turn.completed":
            raise RuntimeError("Incomplete GPT response")
        reply = replies[-1]
        usage = events[-1].get("usage", {})
    elif provider == "claude":
        data = json.loads(out)
        if data.get("is_error"):
            raise RuntimeError("Claude returned an error.")
        reply = data["result"]
        usage = data.get("usage", {})
        if data.get("modelUsage"):
            model = ", ".join(data["modelUsage"])
    else:
        data = json.loads(out)
        reply = data["response"]
        usage = data.get("stats", {}).get("models", {})
        if usage:
            model = ", ".join(usage)
    return {"status": "answered", "reply": reply[:6000], "usage": usage, "model": model}

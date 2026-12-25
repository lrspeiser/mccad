"""Private, opt-in subscription test. Only the real native test user sends design prompts."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HOST = Path(__file__).with_name("native_user_mcp.py").resolve()
PROMPTS = [
    "Compare our options for the 2025 FIRST Robotics Competition. We’re starting from scratch. Use only the attached REEFSCAPE game manual. No web or other robots. What should we focus on? Show me two strategies and recommend one. Save the key constraints in the project. Hold off on CAD until I choose.",
    "Let's go for reliable CORAL station pickup and repeatable L2 and L3 scoring, then a simple autonomous preload and parking. Build the full-size editable robot in Outpace now. Show me the drive, pickup, lift and scoring mechanism together. Show an early CAD preview, then finish the assembly. Make reasonable assumptions and flag them. Use just the manual. No orders or machine jobs.",
    "Can that robot actually pick up and score? Check the starting limits, handoff and lift travel in Outpace. If something collides, try a fix and recheck it. Give me the draft assembly instructions for the best version we have. Tell me what is still unproven before we build it. If the CAD didn't finish, finish the editable preview first. Use only our project and the manual.",
]


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)


async def transcript(call, key):
    pages = await call("project_chat_read", **key, limit=100, include_activity=True)
    while (offset := pages["next_offset"]) is not None:
        more = await call(
            "project_chat_read", **key, limit=100, offset=offset, include_activity=True
        )
        pages["messages"].extend(more["messages"])
        pages["next_offset"] = more["next_offset"]
    return pages


async def trial(opts, quality):
    name = opts.provider + "-" + quality
    root = opts.output / name
    history = []
    if opts.continue_after_error:
        src = json.loads((root / "source.json").read_bytes())
        params = json.loads((root / "start.json").read_bytes())
        history = json.loads((root / "finish.json").read_bytes())
        if (
            not opts.live
            or src["provider"] != opts.provider
            or src["quality"] != quality
            or params["prompts"] != PROMPTS
            or not history
            or not history[-1]["error"]
            or len(history) >= len(PROMPTS)
            or len(list(root.glob("workspace/desktop/traces/*.jsonl"))) != len(history)
            or (root / "test").resolve() != opts.host
            or (root / "Engine").resolve() != (opts.app / "Contents/Resources/Engine").resolve()
        ):
            raise ValueError("Only continue a stopped live project with an unsent next prompt.")
    else:
        root.mkdir(mode=0o700)
        (root / "test").symlink_to(opts.host)
        (root / "Engine").symlink_to(opts.app / "Contents/Resources/Engine")
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "PATH",
            "OUTPACE_COMPONENT_CACHE",
            "OUTPACE_CLI_GEMINI",
            "OUTPACE_CLI_CLAUDE",
            "OUTPACE_CLI_CODEX",
        }
    }
    u = StdioServerParameters(
        command=sys.executable,
        args=[str(HOST), str(root), str(opts.app), "--attachments-only"],
        env=env,
    )
    m = StdioServerParameters(
        command=str(opts.app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={
            **env,
            "MCCAD_DESKTOP": "1",
            "MCCAD_OUT": str(root / "workspace"),
            "MCCAD_STUDIO_DIR": str(root / "studio"),
        },
    )
    async with (
        stdio_client(u) as a,
        ClientSession(*a) as user,
        stdio_client(m) as b,
        ClientSession(*b) as engine,
    ):
        await user.initialize()
        await engine.initialize()

        async def call(tool, **kw):
            ui = tool.startswith("user_")
            reply = await (user if ui else engine).call_tool(tool, kw if ui else {"request": kw})
            if reply.isError:
                raise ValueError(reply.content[0].text[:300])
            data = reply.structuredContent or json.loads(reply.content[0].text)
            if data.get("rejected"):
                raise ValueError(data["rejected"])
            return data

        if history:
            key = {"project": src["project"], "branch": "main"}
            state = await call("user_open", **key)
            assert state["project"] == key["project"] and state["mode"] == "agent"
        else:
            state = await call("user_new_design")
            assert not state["running"] and not state["messages"] and state["mode"] == "agent"
            key = {"project": state["project"], "branch": "main"}
        state = await call("user_quality", quality=quality, engine=opts.provider)
        assert state["research"] is False
        assert state["engine"] == opts.provider and state["quality"] == quality
        if state["parallel_design"]:
            await call("user_parallel_design", enabled=False)
        data = opts.manual.read_bytes()
        ref = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        if ref["sha256"] != "dc6aa9ddbeba25c679c58bae746bde14dba2af79a61a65d8c5f575ca6cdfd523":
            raise ValueError("Use the original 2025 manual")
        if history:
            doc = await call("workflow_read", **key)
            assert [x["id"] for x in doc["attachments"]] == [ref["sha256"]]
            start = params["start"]
            (root / "finish.json").rename(root / f"interrupted-{len(history)}.json")
        else:
            upload = await call("artifact_register", format="evidence", **ref)
            while (offset := upload["next_offset"]) is not None:
                chunk = base64.b64encode(data[offset : offset + 46080]).decode()
                upload = await call(
                    "artifact_register", format="evidence", offset=offset, data_base64=chunk, **ref
                )
            await call("workflow_attach_registered", **key, filename="2025GameManual.pdf", **ref)
            doc = await call("workflow_read", **key)
            assert (
                len(doc["attachments"]) == 1
                and doc["attachments"][0]["id"] == ref["sha256"]
                and not doc["notes"]
            )
            save(root / "source.json", dict(**key, **ref, quality=quality, provider=opts.provider))
            print(name, "ready", flush=True)
            if not opts.live:
                return
            start = time.time()
            save(root / "start.json", {"start": start, "prompts": PROMPTS})
        last = None
        for n, text in enumerate(PROMPTS[len(history) :], len(history) + 1):
            chat = await transcript(call, key)
            question = next(iter(chat.get("questions") or []), {})
            state = await call("user_view")
            assert (
                not state["running"]
                and state["project"] == key["project"]
                and not state["draftBytes"]
            )
            at = time.time()
            state = await call("user_message", text=text, answer=question.get("prompt"))
            print(name, n, "sent", state.get("running"), flush=True)
            while True:
                state = await call("user_view")
                tick = round(time.time() - start, 2)
                save(root / "state.json", state)
                record = {
                    k: state.get(k)
                    for k in (
                        "running",
                        "messages",
                        "versions",
                        "visibleCAD",
                        "options",
                        "completed",
                        "failed",
                        "error",
                        "engine",
                        "quality",
                        "allowance",
                        "turn",
                        "visuals",
                        "question",
                    )
                }
                if record != last:
                    with (root / "timeline.jsonl").open("a") as f:
                        print(json.dumps(dict(phase=n, seconds=tick, **record)), file=f)
                    if record["visibleCAD"] and (not last or not last["visibleCAD"]):
                        await call("user_view", capture=f"first-{n}")
                    last = record
                if not state["running"]:
                    break
                await asyncio.sleep(2)
            await call("user_view", capture=f"phase-{n}")
            chat = await transcript(call, key)
            save(root / f"chat-{n}.json", chat)
            save(root / f"workflow-{n}.json", await call("workflow_read", **key))
            history.append(dict(phase=n, started=at, seconds=round(time.time() - at, 2), **record))
            save(root / "progress.json", history)
            print(
                name,
                n,
                "finished",
                history[-1]["seconds"],
                state.get("error"),
                state.get("allowance"),
                flush=True,
            )
            if state.get("error"):
                break
        save(root / "finish.json", history)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("output", "manual", "host", "app"):
        parser.add_argument("--" + flag, required=True, type=lambda p: Path(p).resolve())
    parser.add_argument("--provider", required=True, choices=["claude", "gemini", "codex"])
    parser.add_argument(
        "--modes", nargs="+", choices=["economy", "includedMax"], default=["includedMax", "economy"]
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Consume subscription usage. A dry run only imports the PDF.",
    )
    parser.add_argument(
        "--continue-after-error",
        action="store_true",
        help="Reopen a stopped trial and send only remaining prompts. Requires --live.",
    )
    opts = parser.parse_args()
    opts.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    for quality in opts.modes:
        await trial(opts, quality)


if __name__ == "__main__":
    os.umask(0o077)
    asyncio.run(main())

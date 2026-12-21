"""One private seat in the Outpace blind integration experiment. No access to peer tools."""

import asyncio
import base64
import hashlib
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

PROJECT = "rear-service"
HALF = 360
GAP = 8


def dump(file, data):
    file.write_text(json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False))


def log(path, action, **data):
    with (path / "events.jsonl").open("a") as stream:
        stream.write(json.dumps(dict(time=time.time(), action=action, **data)) + "\n")


def model(specs):
    graph = {"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}}

    def plate(name, w, h, z, center):
        body = name + "_stock"
        graph["features"][body] = {
            "op": "rectangle_extrude",
            "origin": [0, 0, 0],
            "size": [w, h],
            "height": z,
        }
        if name != "rail":
            for i, dx in enumerate((7, w - 7)):
                tool = f"{name}_p{i}"
                next_body = f"{name}_cut{i}"
                graph["features"][tool] = {
                    "op": "cylinder",
                    "origin": [dx, h / 2, -1],
                    "radius": 2.5,
                    "height": z + 2,
                }
                graph["features"][next_body] = {"op": "cut", "stock": body, "tool": tool}
                body = next_body
        graph["parts"][name] = {"body": body, "density_kg_m3": 2700}
        graph["occurrences"][name] = {
            "part": name,
            "origin": [center - w / 2, -363 - h / 2, 106 if name == "rail" else 111],
        }

    plate("rail", HALF * 2, 56, 5, 0)
    for spec in specs:
        plate(spec["id"], spec["width"], spec["depth"], spec["height"], spec["x"])
    return {"kind": "custom.v1", "graph": graph}


@asynccontextmanager
async def client(app, path):
    env = {"MCCAD_OUT": str(path / "store"), "MCCAD_STUDIO_DIR": str(path / "studio")}
    if os.getenv("OUTPACE_COMPONENT_CACHE"):
        env["OUTPACE_COMPONENT_CACHE"] = os.environ["OUTPACE_COMPONENT_CACHE"]
    path.mkdir(parents=True, exist_ok=True)
    params = StdioServerParameters(command=app, args=["--mcp"], env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def call(tool, **request):
            start = time.time()
            result = await session.call_tool(
                tool, {"request": request}, read_timeout_seconds=timedelta(minutes=22)
            )
            if result.isError:
                log(path, "error", tool=tool, message=result.content[0].text[:220])
                raise ValueError(result.content[0].text[:520])
            if tool not in ("artifact_read", "artifact_register"):
                log(path, "mcp", tool=tool, started=start)
            return result.structuredContent or json.loads(result.content[0].text)

        yield call


async def fetch(call, handle, name, out):
    buf = bytearray()
    while True:
        part = await call("artifact_read", handle=handle, name=name, limit=65536, offset=len(buf))
        buf.extend(base64.b64decode(part["base64"]))
        if part["next_offset"] is None:
            break
    assert hashlib.sha256(buf).hexdigest() == part["sha256"]
    out.write_bytes(buf)


async def archive(call, out, branch):
    bundle = await call("project_bundle", project=PROJECT, branch=branch)
    await fetch(call, bundle["handle"], bundle["name"], out)


async def register_file(call, path, fmt):
    data = path.read_bytes()
    req = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "format": fmt}
    state = await call("artifact_register", **req)
    while (pos := state["next_offset"]) is not None:
        state = await call(
            "artifact_register",
            **req,
            offset=pos,
            data_base64=base64.b64encode(data[pos : pos + 46080]).decode(),
        )
    return req


async def restore(call, path, branch):
    req = await register_file(call, path, "mccad")
    return await call("project_import", sha256=req["sha256"], size=req["size"], branch=branch)


async def commit(call, draft):
    if not draft.get("can_commit"):
        raise ValueError(str(draft.get("issues"))[:500])
    return await call(
        "change_commit", project=PROJECT, preview=draft["handle"], revision=draft["revision"]
    )


async def initial(path, app):
    async with client(app, path) as call:
        draft = await call(
            "change_preview",
            key="new-rail",
            project=PROJECT,
            source=model([]),
            metadata={
                "title": "Rear service rail",
                "intent": "Removable test fixtures for the 971 robot. Concept only.",
            },
        )
        dump(path / "initial.json", draft)
        base = await commit(call, draft)
        dump(path / "base.json", base)
        await archive(call, path / "rail.mccad", "main")
        print(base["revision"], flush=True)


if __name__ == "__main__" and sys.argv[1] == "init":
    asyncio.run(initial(Path(sys.argv[2]), sys.argv[3]))


async def prepare(path, app):
    adm = json.loads((path / "assignment.json").read_text())
    async with client(app, path) as call:
        status = await restore(call, path / "rail.mccad", "main")
        assert status["head"] == adm["base"]
        await call("revision_branch", project=PROJECT, name=adm["id"], revision=adm["base"])
        pin = await call("revision_read", project=PROJECT, branch=adm["id"])
        dump(path / "pinned.json", pin)
        log(path, "ready", base=adm["base"])


def seat(path, app):
    # There is deliberately no team membership, sibling query, arbitrary file path or history argument.
    server = FastMCP("Outpace private design")
    spec = json.loads((path / "assignment.json").read_text())

    @server.tool()
    def inspect_rail() -> dict:
        """Read your private brief and the starting Outpace rail revision. Coordinates are mm."""
        if not (path / "pinned.json").is_file():
            raise ValueError("No pinned base")
        log(path, "inspect")
        return {
            "revision": spec["base"],
            "brief": spec["goal"],
            "constraints": spec["limits"],
            "rail": "X [-360,360], depth 56, top Z=111. Your part is centered at Y=-363. Two 5 mm through holes will be cut 7 mm in from the ends. X=0 is chassis center.",
        }

    submission_lock = asyncio.Lock()

    @server.tool()
    async def submit_block(center_x: int, width: int, depth: int, height: int, reason: str) -> dict:
        """Generate a two-hole mount in Outpace, check the pinned branch, and seal the first successful design. Dimensions are whole mm."""
        async with submission_lock:
            if (path / "sealed.json").exists():
                return {"status": "Already sealed"}
            limits = spec["limits"]
            for key, v in [
                ("center_x", center_x),
                ("width", width),
                ("depth", depth),
                ("height", height),
            ]:
                if not limits[key][0] <= v <= limits[key][1]:
                    return {"error": key + " outside your range", "limits": limits[key]}
            if abs(center_x) + width / 2 > 356:
                return {"error": "Leave at least 4 mm at the rail's ends"}
            if not reason.strip() or len(reason) > 280:
                return {"error": "Use a short sentence under 280 characters"}
            block = {
                "id": spec["id"],
                "x": center_x,
                "width": width,
                "depth": depth,
                "height": height,
                "reason": reason,
            }
            log(path, "proposal", block=block)
            async with client(app, path) as call:
                draft = await call(
                    "change_preview",
                    project=PROJECT,
                    key="design-" + spec["id"],
                    branch=spec["id"],
                    base=spec["base"],
                    source=model([block]),
                )
                dump(path / "preview.json", draft)
                if not draft["can_commit"]:
                    return {"error": "Outpace blocked the geometry", "issues": draft["issues"]}
                accepted = await commit(call, draft)
                await archive(call, path / "proposal.mccad", spec["id"])
                sealed = {
                    "block": block,
                    "revision": accepted["revision"],
                    "base": spec["base"],
                    "at": time.time(),
                    "digest": hashlib.sha256((path / "proposal.mccad").read_bytes()).hexdigest(),
                }
                dump(path / "sealed.json", sealed)
                log(path, "sealed", revision=sealed["revision"])
                return {
                    "status": "Sealed on private branch",
                    "revision": accepted["revision"],
                    "block": block,
                    "assembly_check": "pending",
                }

    server.run()


def review_seat(path):
    server = FastMCP("Outpace private position review")

    @server.tool()
    def inspect_move() -> dict:
        """Return your own sealed design and the proposed change in millimetres."""
        log(path, "inspect")
        return json.loads((path / "assignment.json").read_text())

    @server.tool()
    async def record_decision(accept: bool, explanation: str) -> dict:
        """Accept the changed location for the concept, or hold it for review. Give one specific reason."""
        if not explanation.strip() or len(explanation) > 400:
            return {"error": "Please use 1-400 characters"}
        if (path / "sealed.json").exists():
            return {"result": "Decision already recorded"}
        dump(
            path / "sealed.json", {"accept": accept, "explanation": explanation, "at": time.time()}
        )
        log(path, "sealed", accept=accept)
        return {"result": "Decision recorded"}

    server.run()


def one_turn(path, app):
    """Outpace's ephemeral subscription adapter, scoped to a single MCP server in an empty cwd."""
    import subprocess
    import tempfile

    from mccad.codex_chat import DEFAULT_MODEL
    from mccad.studio.providers import launch

    if (path / "sealed.json").exists():
        raise RuntimeError("Already submitted")
    node = json.loads((path / "assignment.json").read_text())
    env = {
        k: v
        for k, v in os.environ.items()
        if k in ("PATH", "HOME", "LANG", "USER", "TMPDIR", "LOGNAME", "SHELL", "LC_ALL")
    }
    env["PATH"] = (
        env.get("PATH", "")
        + ":/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS"
    )
    review = "proposed_x" in node
    mcp = {
        "command": sys.executable,
        "args": [str(Path(__file__).resolve()), "vote" if review else "tools", str(path), app],
        "env": {"OUTPACE_COMPONENT_CACHE": os.environ.get("OUTPACE_COMPONENT_CACHE", "")},
    }
    prompt = (
        "You are designing one removable test fixture for a robot's rear service rail in Outpace. "
        "Use only the two provided Outpace MCP tools. First inspect_rail, then choose your own dimensions and location that best achieve your assignment. "
        "Submit with submit_block once. Retry only if the tool rejects it. Never assume a complete robot fit. "
        "Finish in one short sentence about your design.\n" + node["goal"]
    )
    if review:
        prompt = (
            "Review a proposed change to your removable test fixture on a robot service rail. "
            "Use only inspect_move and record_decision. Inspect your prior proposal and proposed new center. "
            "Decide whether to accept the move for this concept under your original brief, or hold it for further work. "
            "Your target is a preference and the permitted interval a hard limit. Dimensions and everything else stay fixed. "
            "Consider performance impacts beyond geometric compliance. Record your decision and give a concrete, concise reason. "
            "No physical tests have been run. Finish with one sentence."
        )
    log(path, "start", model=DEFAULT_MODEL)
    with tempfile.TemporaryDirectory() as cwd:
        cmd = launch("gpt", DEFAULT_MODEL, mcp, Path(cwd), env)
        result = subprocess.run(
            cmd,
            cwd=cwd,
            input=prompt,
            text=True,
            capture_output=True,
            env=env,
            timeout=440,
            check=False,
        )
    events = []
    for line in result.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    items = [e["item"] for e in events if e.get("type") == "item.completed"]
    tools = [i["tool"] for i in items if i["type"] == "mcp_tool_call"]
    reply = [i["text"] for i in items if i["type"] == "agent_message"]
    state = {
        "model": DEFAULT_MODEL,
        "tools": tools,
        "reply": reply[-1] if reply else "",
        "usage": next((e["usage"] for e in events if e.get("type") == "turn.completed"), {}),
        "session": next(
            (e["thread_id"] for e in events if e.get("type") == "thread.started"), None
        ),
    }
    if not (path / "sealed.json").exists():
        state["error"] = [
            str(e)[:450] for e in events if e.get("type") in ("error", "turn.failed")
        ][-2:]
        state["stderr"] = result.stderr[-420:]
        state["tool_failure"] = [
            str(i.get("error") or i.get("result"))[:380]
            for i in items
            if i["type"] == "mcp_tool_call"
        ][-2:]
    dump(path / "turn.json", state)
    log(path, "finish", tools=tools)
    return state


def user_server(path, app):
    server = FastMCP("Blind Outpace test user")

    @server.tool()
    async def send_assignment() -> dict:
        """Run one pre-registered isolated Outpace design turn."""
        return await asyncio.to_thread(one_turn, path, app)

    server.run()


if __name__ == "__main__" and sys.argv[1] in ("tools", "chat", "vote"):
    if sys.argv[1] == "vote":
        review_seat(Path(sys.argv[2]))
    else:
        (seat if sys.argv[1] == "tools" else user_server)(Path(sys.argv[2]), sys.argv[3])

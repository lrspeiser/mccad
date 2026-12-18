"""Walk native chat and each workflow route on an isolated single-preview project."""

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(app, root, clicks):
    assert (root / "workspace").is_dir() and (root / "test").is_file()
    host = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(root), str(app)],
    )
    backend = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={"MCCAD_OUT": str(root / "workspace"), "MCCAD_STUDIO_DIR": str(root / "studio")},
    )
    async with (
        stdio_client(host) as native,
        ClientSession(*native) as user,
        stdio_client(backend) as io,
        ClientSession(*io) as mcp,
    ):
        await user.initialize()
        await mcp.initialize()

        async def call(tool, **args):
            local = tool.startswith("user_")
            result = await (user if local else mcp).call_tool(
                tool, args if local else {"request": args}
            )
            assert not result.isError, result.content[0].text[:250]
            return result.structuredContent or json.loads(result.content[0].text)

        first = await call("user_view")
        assert not first["running"] and not first.get("draftBytes")
        key = {"project": first["project"], "branch": "main"}
        chat = await call("project_chat_read", **key)
        assert len(chat["options"]) == 1
        run = chat["options"][0]["id"]
        guide = await call("make_guide_read", **key, run=run)
        for _ in range(40):
            if (await call("viewer_context")).get("run") == run:
                break
            await asyncio.sleep(0.25)
        else:
            raise ValueError("Open a saved single CAD preview before this test")
        doc = await call("workflow_read", **key)
        tools = {tool.name: tool for tool in (await mcp.list_tools()).tools}
        registry = Path(__file__).resolve().parents[2] / "contracts/mcp-roadmap.csv"
        with registry.open() as stream:
            expected_tools = {
                row["tool"]
                for row in csv.DictReader(stream)
                if row["status"] in {"available", "desktop_only"}
            }
        assert tools.keys() == expected_tools, tools.keys() ^ expected_tools
        schema = tools["workflow_focus"].inputSchema
        choices = schema["properties"]["request"]
        if "$ref" in choices:
            choices = schema["$defs"][choices["$ref"].split("/")[-1]]
        targets = choices["properties"]["panel"]["enum"]
        (root / "registered.json").write_text(json.dumps(sorted(tools)))
        rail = [
            "files",
            "environment",
            "options",
            "design",
            "simulate",
            "checks",
            "electrical",
            "parts",
            "make",
            "history",
        ]
        assert set(targets) == set(rail) | {"brief", "exports", "library"}
        events = []

        async def capture(name, panel, details=False):
            state = await call("user_view", capture=name)
            print(
                name,
                state.get("panel"),
                state.get("details"),
                state.get("composerWidth"),
                flush=True,
            )
            assert (
                state["project"] == key["project"]
                and not state["running"]
                and not state.get("draftBytes")
            )
            assert (
                state.get("panel") == panel and state["details"] == details and not state["drawing"]
            )
            assert not state["inspectingSTEP"] and state["messages"] == first["messages"]
            compact = panel in ("design", "make", None) and not details
            assert (state["composerWidth"] == first["composerWidth"]) == compact
            events.append(
                {
                    "test": name,
                    "panel": panel,
                    "details": details,
                    "chatWidth": state["composerWidth"],
                }
            )

        async def click(name, x, y, panel, details=False):
            await call("user_click", x=x, y=y)
            await capture(name, panel, details)

        await capture("home", None)
        if clicks:
            # Fixed-size test host. The example has one CAD preview, no motion and a guide.
            await click("header-files", 250, 28, "files")
            await click("header-return", 250, 28, None)
            await click("open-files", 250, 28, "files")
            await click("reopen-current-file", 179, 267, None)
            await click("chat-options", 1050, 109, "options")
            await click("canvas-open", 428, 259, "design")
            await click("chat-make", 1138, 109, "make")
            # Loading the guide starts a fresh bundled MCP process and changes the scroll offset.
            await asyncio.sleep(6)
            await capture("inline-guide", "make")
            await click("guide-exports", 1278, 449, "make", True)
            await click("exports-guide", 179, 123, "make")
            await click("chat-close", 1138, 109, "design")
            await click("chat-checks", 1120, 693, "checks")
            for index, panel in enumerate(rail):
                if events[-1]["panel"] in ("design", "make", None):
                    await click("tools-from-" + events[-1]["test"], 250, 28, "files")
                await click("rail-" + panel, 43, 92 + 55 * index, panel)
        for name in targets:
            receipt = await call("workflow_focus", **key, panel=name)
            for _ in range(60):
                await asyncio.sleep(0.2)
                v = await call("viewer_context", command=receipt["command"])
                if v["receipt"]["status"] != "queued":
                    break
            assert v["receipt"]["status"] == "applied", v["receipt"]
            await asyncio.sleep(0.45)
            expected = {"library": "files", "exports": "make", "brief": "environment"}.get(
                name, name
            )
            await capture("mcp-" + name, expected, name == "exports")
            view = await call("viewer_context")
            assert view.get("run") == run and view["viewport"]["panel"] == expected
        wrong = await call("workflow_focus", **(key | {"branch": "not-this-branch"}), panel="parts")
        for _ in range(50):
            await asyncio.sleep(0.2)
            v = await call("viewer_context", command=wrong["command"])
            if v["receipt"]["status"] != "queued":
                break
        assert v["receipt"]["status"] == "rejected" and v.get("run") == run
        assert await call("project_chat_read", **key) == chat
        assert await call("workflow_read", **key) == doc
        assert (await call("make_guide_read", **key, run=run))["guide"] == guide["guide"]
        (root / "navigation.json").write_text(json.dumps(events, indent=2))
        print(
            "Verified routes",
            len(events),
            "wrong branch rejected, chat, workflow, guide and CAD unchanged",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--clicks", action="store_true", help="Also click the fixed-size desk sign fixture"
    )
    args = parser.parse_args()
    asyncio.run(check(args.app.resolve(), args.folder.resolve(), args.clicks))

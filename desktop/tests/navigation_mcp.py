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
            "design",
            "environment",
            "options",
            "simulate",
            "checks",
            "electrical",
            "parts",
            "make",
            "history",
            "purchasing",
            "assembly",
        ]
        assert set(targets) == set(rail) | {"brief", "exports", "library", "testing"}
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
            if panel != "files":
                assert state["topic"] == (panel or "design")
                assert state["composerWidth"] == first["composerWidth"]
            else:
                assert state["composerWidth"] > 230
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
            home = await call("user_view")
            assert home["copyCount"] == home["transcriptCount"] > 0
            if "copyPoint" in home:
                x, y = home["copyPoint"]
                single = await call("user_click", x=x, y=y)
                assert single.get("clipboardBytes", 0) > 0
            for mode in ("thread", "all"):
                if mode == "all":
                    await call("user_click", x=70, y=225)
                copied = await call("user_copy_transcript")
                assert copied["allMessages"] == (mode == "all") and copied["selectedLength"] > 0
                assert copied["copyCount"] == copied["transcriptCount"]
                if mode == "all":
                    assert copied["transcriptCount"] >= copied["messages"]
                header = await call("user_click", x=560, y=25)
                assert copied["clipboardHash"] == header["clipboardHash"]
                print("Copy", mode, copied["clipboardBytes"], flush=True)
            await call("user_click", x=70, y=187)
            dy = 37 if home["exports"] else 0
            if dy:
                await call("user_click", x=70, y=262)
                files = await call("user_view", capture="generated-files")
                assert files["filesOnly"] and files["transcriptCount"] == home["exports"]
                assert files["fileActions"].count("chat-save-export") == home["exports"]
                receipts = [m["manufacturing"] for m in chat["messages"] if m.get("manufacturing")]
                if any(r["process"] == "print" for r in receipts):
                    assert "chat-open-bambu" in files["fileActions"]
                await call("user_click", x=70, y=187)
            await call("user_click", x=70, y=259 + dy)
            # The thread rail never goes away, including when a thread is clicked twice.
            for index, panel in enumerate(rail):
                y = [101, 187, 295, 334, 373, 412, 451, 490, 529, 568, 607, 646][index]
                if index > 1:
                    y += dy
                await click("rail-" + panel, 70, y, panel)
                await click("stay-" + panel, 70, y, panel)
                if index:
                    y_tools = 705 + dy
                    await click("tools-" + panel, 52, y_tools, panel, True)
                    await click("hide-" + panel, 52, y_tools, panel)
        for name in targets:
            receipt = await call("workflow_focus", **key, panel=name)
            for _ in range(60):
                await asyncio.sleep(0.2)
                v = await call("viewer_context", command=receipt["command"])
                if v["receipt"]["status"] != "queued":
                    break
            assert v["receipt"]["status"] == "applied", v["receipt"]
            await asyncio.sleep(0.45)
            expected = {
                "library": "files",
                "exports": "make",
                "brief": "environment",
                "testing": "checks",
            }.get(name, name)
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
        "--clicks",
        action="store_true",
        help="Click each thread and its tools in the fixed-size test host",
    )
    args = parser.parse_args()
    asyncio.run(check(args.app.resolve(), args.folder.resolve(), args.clicks))

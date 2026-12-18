"""Exercise the native Environment → Options → Design workflow in a fresh isolated workspace."""

import argparse
import asyncio
import base64
import json
import os
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def example():
    def proposal(key, name, approach, part, risk, benefit, tradeoff, principle, action, test):
        return {
            "id": key,
            "name": name,
            "approach": approach,
            "load_path": "Handle → " + part + " → rim",
            "benefits": [benefit],
            "tradeoffs": [tradeoff],
            "release_blockers": ["Verify grip with wet hands."],
            "diagram": {
                "constraint": "Wet rim · prevent slip",
                "action": action,
                "test": test,
                "principle": principle,
            },
            "manufacturing": [
                {
                    "part": part,
                    "material": "Stainless steel",
                    "process": "Machine a prototype",
                    "operations": ["Shape contact surface", "Deburr"],
                    "inspection": "Check contact along the rim.",
                }
            ],
            "failures": [
                {
                    "mode": risk,
                    "effect": "The opener loses contact.",
                    "mitigation": "Adjust contact profile.",
                    "validation": test,
                    "consequence": "medium",
                }
            ],
        }

    return {
        "summary": "Both approaches need to hold a wet rim. Compare grip effort and how easily the mechanism can be cleaned.",
        "requirements": [
            {
                "statement": "Maintain contact",
                "acceptance": "Open without slipping.",
                "source": "Example brief",
            }
        ],
        "concepts": [
            proposal(
                "handle",
                "Long squeeze lever",
                "Use a pivoted handle to press the jaws against the rim.",
                "Pivot arm",
                "Jaw slip",
                "Less squeeze force for a given clamping load.",
                "A longer handle takes more drawer space.",
                "lever",
                "Use leverage to close the jaws.",
                "Measure squeeze force and count slips.",
            ),
            proposal(
                "wheel",
                "Crank and drive wheel",
                "Turn the crank to feed the rim between two wheels.",
                "Drive wheel",
                "Wheel slip",
                "Continuous feed around the can.",
                "More crevices to clean.",
                "rotation",
                "Grip the rim between rotating wheels.",
                "Measure crank torque and count slips.",
            ),
        ],
        "questions": ["How much storage space is available?"],
    }


def fixture(concept):
    """One illustrative component per option. No complete mechanism or fit claim."""

    def cyl(x, y, r, z, h):
        return {"op": "cylinder", "origin": [x, y, z], "radius": r, "height": h}

    def join(a, b):
        return {"op": "fuse", "left": a, "right": b}

    def cut(a, b):
        return {"op": "cut", "stock": a, "tool": b}

    if concept == "handle":
        name = "pivot_arm"
        f = {
            "bar": {"op": "box", "size": [120, 18, 5], "origin": [0, -9, 0]},
            "end": cyl(0, 0, 9, 0, 5),
            "boss": cyl(120, 0, 11, 0, 7),
            "cap": join("bar", "end"),
            "blank": join("cap", "boss"),
            "pivot": cyl(120, 0, 4, -1, 9),
            "drill": cut("blank", "pivot"),
            "hanging": cyl(0, 0, 3, -1, 8),
            "body": cut("drill", "hanging"),
        }
    else:
        name = "drive_wheel"
        f = {
            "spool": cyl(0, 0, 18, 0, 7),
            "hub": cyl(0, 0, 7, 0, 14),
            "blank": join("spool", "hub"),
            "drill": cyl(0, 0, 3, -1, 16),
            "ring": cut("blank", "drill"),
        }
        from math import cos, pi, sin

        prev = "ring"
        for i in range(6):
            angle = i * pi / 3
            f["hole" + str(i)] = cyl(
                round(12 * cos(angle), 3), round(12 * sin(angle), 3), 2.75, -1, 9
            )
            current = "body" if i == 5 else "cut" + str(i)
            f[current] = cut(prev, "hole" + str(i))
            prev = current
    return {
        "kind": "custom.v1",
        "graph": {
            "unit": "mm",
            "version": "model.v1",
            "features": f,
            "parts": {name: {"body": "body", "density_kg_m3": 7800}},
            "occurrences": {name: {"part": name, "origin": [0, 0, 0]}},
        },
    }


async def exercise(args):
    dest = args.output.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    env = {"MCCAD_OUT": str(dest / "workspace"), "MCCAD_STUDIO_DIR": str(dest / "studio")}
    params = StdioServerParameters(
        command=str(args.app / "Contents/MacOS/McCAD"), args=["--mcp"], env=env
    )
    key = {"project": "kitchen", "branch": "main"}
    comparison = example()
    if args.copy_review:
        # Only the review is copied. The live app never receives selection commands.
        if args.with_cad:
            raise ValueError("Synthetic CAD can only be linked to the built-in example")
        source_env = None
        if args.review_workspace:
            root = args.review_workspace.resolve(strict=True)
            source_env = {"MCCAD_OUT": str(root), "MCCAD_STUDIO_DIR": str(root.parent / "studio")}
        source = StdioServerParameters(command=params.command, args=["--mcp"], env=source_env)
        async with stdio_client(source) as channels, ClientSession(*channels) as reader:
            await reader.initialize()
            response = await reader.call_tool(
                "workflow_read", {"request": {"project": args.copy_review, "branch": "main"}}
            )
            if response.isError:
                raise ValueError(response.content[0].text[:300])
            document = response.structuredContent or json.loads(response.content[0].text)
            comparison = document["review"]
            if (
                not comparison
                or len(comparison["concepts"]) != 2
                or document["review_brief_version"] != document["brief_version"]
            ):
                raise ValueError("Select a project with a current two-option review")
    if args.motion and not args.copy_review:
        raise ValueError("Use --copy-review with a two-motion review for --motion")
    if args.motion:
        env["OUTPACE_TEST_SIMULATE"] = "1"
    first, second = (c["id"] for c in comparison["concepts"])
    async with stdio_client(params) as io, ClientSession(*io) as client:
        await client.initialize()

        async def call(name, **kwargs):
            r = await client.call_tool(name, {"request": {**key, **kwargs}})
            if r.isError:
                raise ValueError(r.content[0].text[:350])
            return r.structuredContent or json.loads(r.content[0].text)

        assert (await call("workflow_read"))["version"] == 0
        notes = (
            "Design a kitchen can opener.\n\nKeep a wet rim engaged.\nTry cans up to 100 mm across."
        )
        doc = await call("workflow_save_notes", expected_version=0, notes=notes)
        if args.copy_review:
            # Reproduce a new pair on top of an earlier, unrelated CAD preview.
            await call("workflow_save_review", expected_version=doc["version"], review=example())
            prior = await call("change_preview", key="previous", source=fixture("handle"))
            doc = await call("workflow_link_evidence", handle=prior["handle"], concept="handle")
        review = await call(
            "workflow_save_review", expected_version=doc["version"], review=comparison
        )
        linked = {}
        for concept in ("handle", "wheel") if args.with_cad else ():
            part = await call("change_preview", key=concept, source=fixture(concept))
            assert (
                part["status"] == "preview"
                and part["solids"] == 1
                and "assembly.glb" in part["sha256"]
            )
            review = await call("workflow_link_evidence", handle=part["handle"], concept=concept)
            linked[concept] = review["evidence"][concept]["run"]
            print("Outpace CAD preview generated for", concept, "one solid", flush=True)
        run = await asyncio.create_subprocess_exec(
            str(args.host.resolve()), "--environment-check", str(dest), env={**os.environ, **env}
        )
        try:
            for _ in range(60):
                live = await client.call_tool("viewer_context", {"request": {}})
                if live.structuredContent and live.structuredContent.get("viewer_open"):
                    break
                await asyncio.sleep(0.3)
            else:
                raise RuntimeError(str(live.content)[:350])
            original = await call("project_chat_read")
            panels = ["environment", "options", "design", "second", "pressFirst", "pressSecond"]
            if args.motion:
                panels.insert(2, "simulate")
            for name in panels:
                section = "design" if name in ("second", "pressFirst", "pressSecond") else name
                extra = (
                    {
                        "concept": second if name in ("second", "pressSecond") else first,
                        "review_version": review["review_version"],
                    }
                    if section == "design"
                    else {}
                )
                if name.startswith("press"):
                    # Reopen Options. The isolated native test user presses the named button.
                    packet = await call("workflow_focus", panel="options")
                else:
                    packet = await call("workflow_focus", panel=section, **extra)
                for _ in range(100):
                    await asyncio.sleep(0.25)
                    if (dest / (name + ".png")).exists():
                        break
                    status = await client.call_tool(
                        "viewer_context", {"request": {"command": packet["command"]}}
                    )
                    if (status.structuredContent or {}).get("receipt", {}).get(
                        "status"
                    ) == "rejected":
                        raise RuntimeError(str(status.structuredContent["receipt"]))
                    if run.returncode is not None:
                        raise RuntimeError(f"Host stopped at {name}")
                else:
                    raise TimeoutError(name)
                record = await client.call_tool(
                    "viewer_context", {"request": {"command": packet["command"]}}
                )
                assert record.structuredContent["receipt"]["status"] == "applied", (
                    record.structuredContent["receipt"]
                )
                result = await call("viewer_design_preview", section=section, image=True)
                if section == "simulate":
                    assert record.structuredContent["viewport"]["panel"] == "simulate"
                    assert result["concepts"] == [first, second] and not result["verified_physics"]
                    assert (await call("project_chat_read")) == original
                    assert result.get("chosen") is None
                if section == "design":
                    assert result["chosen"] == extra["concept"]
                    if name != "pressSecond":
                        assert (await call("project_chat_read")) == original
                        assert record.structuredContent["viewport"]["panel"] == "design"
                    if linked:
                        assert result["linked_run"] == linked[extra["concept"]]
                        assert record.structuredContent.get("run") == linked[extra["concept"]]
                    else:
                        assert "linked_run" not in result
                        assert not record.structuredContent.get("run")
                if section == "environment":
                    assert original["queued_count"] == 1
                    for choice in ("Reduce hand effort", "Hold a wet rim"):
                        preview = await call("viewer_design_preview", choice=choice, show=True)
                        assert preview["confirmed"] == "Hold a wet rim"
                        for _ in range(40):
                            state = await client.call_tool(
                                "viewer_context", {"request": {"command": preview["command"]}}
                            )
                            receipt = state.structuredContent["receipt"]
                            if receipt["status"] == "applied":
                                break
                            assert receipt["status"] != "rejected", receipt
                            await asyncio.sleep(0.2)
                        assert receipt.get("selected") == choice, receipt
                    assert original == await call("project_chat_read")
                    print(
                        "Verified previews leave paused message and saved choice intact", flush=True
                    )
                    assert "Can diameter" in result["text"] and "\n" in result["text"]
                (dest / (name + "-summary.png")).write_bytes(
                    base64.b64decode(result["png_base64"], validate=True)
                )
                print("Verified", name, flush=True)
            assert await asyncio.wait_for(run.wait(), timeout=10) == 0
            assert (await call("workflow_read")) == review
        finally:
            if run.returncode is None:
                run.terminate()
                await run.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--with-cad", action="store_true", help="Build and link two isolated part previews over MCP"
    )
    parser.add_argument(
        "--copy-review",
        metavar="PROJECT",
        help="Read a two-option review over MCP and test both selections in an isolated workspace with a paused message",
    )
    parser.add_argument(
        "--motion", action="store_true", help="Exercise Simulate for a two-motion comparison"
    )
    parser.add_argument("--review-workspace", type=Path, help="Use an isolated MCP review source")
    parser.add_argument("app", type=Path)
    parser.add_argument("host", type=Path)
    parser.add_argument("output", type=Path)
    asyncio.run(exercise(parser.parse_args()))

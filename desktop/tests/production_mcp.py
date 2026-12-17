"""Exercise a copied Files draft through the native user host and the app MCP server."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def call(session, name, **args):
    resp = await session.call_tool(name, args if name.startswith("user_") else {"request": args})
    if resp.isError:
        raise ValueError(resp.content[0].text[:500])
    return resp.structuredContent or json.loads(resp.content[0].text)


async def exercise(args):
    dest = args.dest.resolve()
    app = args.app.resolve()
    env = {"MCCAD_OUT": str(dest / "workspace"), "MCCAD_STUDIO_DIR": str(dest / "studio")}
    server = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"), args=["--mcp"], env=env
    )
    gui = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(dest), str(app)],
        env=env,
    )
    async with (
        stdio_client(server) as st,
        ClientSession(*st) as api,
        stdio_client(gui) as g,
        ClientSession(*g) as ui,
    ):
        await api.initialize()
        await ui.initialize()
        key = {"project": args.project, "branch": "main"}
        doc = await call(api, "workflow_read", **key)
        link = doc["evidence"][args.concept]
        handle = link["handle"]
        plan = await call(api, "project_production", handle=handle)
        assert plan["parts"]
        print(
            "Plan",
            len(plan["parts"]),
            [(t["volume"], t["batch"], t["missing"]) for t in plan["totals"]],
        )
        (dest / "scenarios.json").write_text(json.dumps(plan, indent=2))
        before = await call(ui, "user_open", **key)
        print("Open", before)
        assert before["project"] == args.project and "rejected" not in before
        await asyncio.sleep(3)
        print("UI", await call(ui, "user_view", capture="overview"))
        initial = await call(api, "viewer_context")
        print("Initial", {k: initial.get(k) for k in ["title", "run", "viewer_open", "project"]})
        assert initial.get("run") == plan["run"], initial.keys()

        if args.colors:
            assert initial["viewport"]["part_colors"] == "Muted contrast"
            count = initial["viewport"]["muted_count"]
            assert count > 1
            for mode, label in [
                ("Original colors", "original"),
                ("Color by occurrence", "vivid"),
                ("Muted contrast", "muted"),
            ]:
                command = await call(api, "viewer_set_view", run=plan["run"], part_colors=mode)
                for _ in range(100):
                    state = await call(api, "viewer_context", command=command["command"])
                    if state["receipt"]["status"] == "applied":
                        break
                    assert state["receipt"]["status"] != "rejected", state["receipt"]
                    await asyncio.sleep(0.1)
                assert state["viewport"]["part_colors"] == mode
                assert state["viewport"]["muted_count"] == (count if label == "muted" else 0)
                assert state["viewport"]["camera"] == initial["viewport"]["camera"]
                await asyncio.sleep(0.4)
                await call(ui, "user_view", capture=label)
                print("Verified palette", mode, state["viewport"]["muted_count"])
        if args.click:
            clicked = await call(ui, "user_pick", x=args.click[0], y=args.click[1])
            assert "rejected" not in clicked, clicked
            await asyncio.sleep(0.65)
            hit = await call(api, "viewer_context")
            assert (
                hit.get("hit_mm") and hit["viewport"]["production"]["occurrence"] == hit["part"]
            ), hit
            if args.colors:
                assert hit["viewport"]["selection_swatch"] != hit["viewport"]["part_swatch"]
            print("Verified 3D mouse pick", hit["part"], hit["hit_mm"])
            await call(ui, "user_view", capture="picked")

        async def select(occurrence, volume, route=None, amount=None):
            start = time.monotonic()
            packet = await call(
                api,
                "viewer_production",
                handle=handle,
                occurrence=occurrence,
                quantity=volume,
                route=route,
                batch_minor=amount,
            )
            for _ in range(100):
                status = await call(api, "viewer_context", command=packet["command"])
                receipt = status["receipt"]
                if receipt["status"] == "rejected":
                    raise AssertionError(receipt)
                live = status.get("viewport", {}).get("production", {})
                if (
                    receipt["status"] == "applied"
                    and live.get("occurrence") == occurrence
                    and live["quantity"] == volume
                ):
                    assert receipt["run"] == plan["run"] and not live["cad_changed"]
                    return live, time.monotonic() - start
                await asyncio.sleep(0.1)
            raise AssertionError((receipt, status.get("viewport", {}).keys()))

        if args.bed:
            keys = sorted(
                k
                for part in plan["parts"]
                if part["has_stl"]
                and any(r["id"] == "make" and r["sketch"] == "print" for r in part["routes"])
                for k in part["occurrences"]
            )
            assert keys
            report = await call(api, "project_print_bed", handle=handle, occurrences=keys)
            assert report["plates"] == 1 and report["parts"] == keys
            (dest / "plate.json").write_text(json.dumps(report, indent=2))
            for mode in ("home", "commercial"):
                packet = await call(
                    api,
                    "viewer_production",
                    handle=handle,
                    occurrence=keys[0],
                    quantity=1,
                    cost_mode=mode,
                    bed_occurrences=keys,
                    slice_bed=mode == "home",
                )
                for _ in range(500):
                    state = await call(api, "viewer_context", command=packet["command"])
                    receipt = state["receipt"]
                    assert receipt["status"] != "rejected", receipt
                    live = state.get("viewport", {}).get("production") or {}
                    if receipt["status"] == "applied" and live.get("cost_mode") == mode:
                        assert not live.get("error"), live
                        if live.get("seconds"):
                            break
                    await asyncio.sleep(0.2)
                else:
                    raise AssertionError((receipt, live))
                assert live["bed_occurrences"] == keys and not live["cad_changed"]
                assert not live["slicing"] and live["seconds"] == report["seconds"]
                assert live["grams"] == report["grams"]
                assert live["bed_cost_minor"] == report["cost"][mode + "_minor"]
                await asyncio.sleep(0.6)
                await call(ui, "user_view", capture="bed-" + mode)
                print("Verified shared plate", mode, live)

        times = []
        results = []
        parts = sorted(plan["parts"], key=lambda p: p["id"] != "part:" + args.focus)
        for total in plan["totals"]:
            n = total["volume"]
            for part in parts[:1] if args.quick else parts:
                occ = part["occurrences"][0]
                live, elapsed = await select(occ, n)
                assert (
                    live["part"] == part["id"] and live.get("subtotal_minor") == total["batch"]
                ), live
                assert live["missing"] == total["missing"]
                if part["id"] in total["choices"]:
                    assert live["route"] == total["choices"][part["id"]]
                route = next(r for r in part["routes"] if r["id"] == live["route"])
                lot = next(l for l in route["lots"] if l["volume"] == n)
                assert (
                    live.get("part_batch_minor") == lot["batch"]
                    and live["design"] == route["change"]
                )
                if "piece_cost" in route:
                    piece = route["piece_cost"]
                    assert live["piece_cost_minor"] == {
                        k: piece[k] for k in ("labor", "material", "allowance")
                    }
                    assert (
                        sum(live["piece_cost_minor"].values()) * lot["ordered"]
                        + live["setup_minor"]
                        == lot["batch"]
                    )
                times.append(elapsed)
                print(n, occ, live["route"], live.get("part_batch_minor"), round(elapsed, 2))
                results.append(live)
                if part == parts[0] or part["id"] == "part:" + args.extra:
                    await asyncio.sleep(0.55)
                    await call(ui, "user_view", capture=f"{occ}-{n}".lower().replace(".", "-")[:48])
        first = parts[0]
        occ = first["occurrences"][0]
        base, _ = await select(occ, 100)
        for r in first["routes"]:
            live, _ = await select(occ, 100, r["id"])
            assert live["route"] == r["id"]
            price = r["lots"][1]["batch"]
            assert live.get("part_batch_minor") == price
            assert (live.get("subtotal_minor") or 0) == (base.get("subtotal_minor") or 0) - (
                base.get("part_batch_minor") or 0
            ) + (price or 0)
        quoted, _ = await select(occ, 100, "catalog", 12100)
        assert quoted["user_amount"] and quoted["part_batch_minor"] == 12100
        assert (
            quoted["subtotal_minor"]
            == (base.get("subtotal_minor") or 0) - (base.get("part_batch_minor") or 0) + 12100
        )
        different, _ = await select(occ, 1)
        assert not different["user_amount"]
        reset, _ = await select(occ, 100, "auto")
        assert reset == base
        after = await call(ui, "user_view")
        assert all(
            after.get(k) == before.get(k)
            for k in ("messages", "applied", "revision", "options", "project")
        )
        assert doc == await call(api, "workflow_read", **key)
        print(
            "Verified",
            len(times),
            "part/volume selections, route overrides, reset, no CAD or chat changes",
            round(sum(times) / len(times), 3),
            round(max(times), 3),
        )
        (dest / "verified.json").write_text(
            json.dumps({"seconds": times, "screens": results}, indent=2)
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("app", type=Path)
    cli.add_argument("dest", type=Path)
    cli.add_argument("project")
    cli.add_argument("concept")
    cli.add_argument("--focus", default="")
    cli.add_argument("--extra", default="")
    cli.add_argument(
        "--click",
        type=float,
        nargs=2,
        help="Also verify a visible point in the initial Parts viewport, normalized from upper left",
    )
    cli.add_argument(
        "--colors",
        action="store_true",
        help="Test and capture original, vivid and muted assembly colors",
    )
    cli.add_argument(
        "--bed",
        action="store_true",
        help="Run local Bambu Studio for the suggested plate and verify both pricing modes",
    )
    cli.add_argument("--quick", action="store_true")
    asyncio.run(exercise(cli.parse_args()))

"""Drive the actual workspace stdio server, the chat session and the HTTP API."""

import asyncio
import json
from pathlib import Path

import cadquery as cq
import pytest
from starlette.testclient import TestClient

from examples.project_transfer import workspace
from mccad.chat_agent import LABELS
from mccad.design_search import StudyDefinition, screen
from mccad.harness_tree import HarnessTree, harness_tree_solve
from mccad.http import app
from mccad.linkage import FourBar, four_bar_solve


def test_session(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")

    async def run():
        async with workspace(tmp_path, None) as call:
            data = await call(
                "agent_session_start",
                {"project": "plate", "brief": "80 x 45 x 8 plate with a 6 mm hole"},
            )
            assert set(data["tools"]) == set(LABELS)

            async def tool(name, args=None):
                return await call(
                    "agent_session_tool",
                    {"session": data["session"], "tool": name, "arguments": args},
                )

            assert "hole_mm" in (await tool("plate_preview"))["inputSchema"]["properties"]
            with pytest.raises(RuntimeError):
                await tool("change_commit", {})
            with pytest.raises(RuntimeError):
                await tool(
                    "study_define",
                    {"request": json.loads(Path("examples/stand/studio.json").read_text())},
                )
            checks = [
                {
                    "kind": "through_bore",
                    "label": "hole",
                    "center_mm": [40, 22.5],
                    "minimum": 5.99,
                    "maximum": 6.01,
                }
            ]
            await tool("set_brief_checks", {"contract": {"checks": checks}})
            preview = await tool(
                "plate_preview",
                {"width_mm": 80, "depth_mm": 45, "thickness_mm": 8, "hole_mm": 6, "label": "plate"},
            )
            assert preview["ready"] and preview["handle"].startswith(preview["id"] + ".")
            rejected = await tool(
                "plate_preview",
                {
                    "width_mm": 80,
                    "depth_mm": 45,
                    "thickness_mm": 8,
                    "hole_mm": 5,
                    "label": "wrong hole",
                },
            )
            assert not rejected["ready"]
            handoff = {
                "session": data["session"],
                "title": "Plate comparison",
                "options": [preview["id"], rejected["id"]],
            }
            saved = await call("agent_session_handoff", handoff)
            assert saved["applied"] is False
            conversation = tmp_path / "desktop" / "conversations" / "plate" / "main.json"
            history = json.loads(conversation.read_bytes())
            assert history["viewedRun"] == preview["id"]
            assert history["options"][0]["ready"] and not history["options"][1]["ready"]
            receipt = (
                tmp_path
                / "desktop"
                / "chats"
                / history["turn"]
                / ("option-" + preview["id"] + ".json")
            )
            assert json.loads(receipt.read_bytes())["handle"] == preview["handle"]
            with pytest.raises(RuntimeError):
                await call("agent_session_handoff", handoff)
            assert history == json.loads(conversation.read_bytes())
            return data["session"]

    session = asyncio.run(run())
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        r = client.post("/v2/agent/tool", json={"session": session, "tool": "plate_preview"})
        assert r.status_code == 200 and "inputSchema" in r.json(), r.text
        (tmp_path / "agent-sessions" / session.split(".")[0] / "context.json").write_text(
            '{"project":"another"}'
        )
        assert (
            client.post(
                "/v2/agent/tool", json={"session": session, "tool": "plate_preview"}
            ).status_code
            >= 400
        )


def test_search_coverage():
    definition = StudyDefinition(
        **json.loads(Path("examples/stand/studio.json").read_text()),
        strategy="coverage",
        trial_budget=256,
        parallel_trials=5,
        screen_budget=16384,
    )
    rows, _, summary = screen(definition)
    assert summary["eligible"] == 972
    ids = set(summary["planned_trials"])
    picked = [r for r in rows if r["id"] in ids]
    assert (
        len(
            {
                tuple(sorted((k, v) for k, v in r["parameters"].items() if k != "wood"))
                for r in picked
            }
        )
        == 256
    )
    assert {r["architecture"] for r in picked} == {"panel", "bridge", "round"}


def test_four_bar_step(tmp_path):
    req = FourBar(ground_mm=100, crank_mm=40, coupler_mm=70, rocker_mm=70, input_deg=[45, 180])
    solved = four_bar_solve(req)
    assert [p["status"] for p in solved["poses"]] == ["closed", "singular"]
    assert not solved["all_closed"]
    other = four_bar_solve(req.model_copy(update={"branch": "right"}))
    assert solved["poses"][0]["pivots_mm"] != other["poses"][0]["pivots_mm"]
    assert (
        four_bar_solve(req.model_copy(update={"coupler_mm": 55}))["poses"][-1]["status"]
        == "unreachable"
    )

    async def run():
        async with workspace(tmp_path, None) as call:
            k = await call("four_bar_solve", req.model_dump())
            return await call(
                "change_preview", {"project": "linkage", "key": "new", "source": k["source"]}
            )

    proposal = asyncio.run(run())
    assert proposal["can_commit"]
    parts = (
        cq.importers.importStep(str(tmp_path / "v2" / proposal["run"] / "assembly.step"))
        .solids()
        .vals()
    )
    assert len(parts) == 4
    for body in parts:
        assert body.isValid()
        assert len([f for f in body.Faces() if f.geomType() == "CYLINDER"]) == 2


def test_distribution_tree():
    def branch(source, name, load):
        return {
            "parent": source,
            "device": name,
            "route_mm": [[0, 0, 0], [0, 1000, 0]],
            "conductor_mohm_per_m": 10,
            "contacts_loop_mohm": 0,
            "ampacity_a": 30,
            "protection_a": 20,
            "local_load_a": load,
            "min_v": 11.3,
        }

    req = HarnessTree(
        source="BAT",
        source_v=12,
        source_limit_a=30,
        feeds=[branch("hub", "motor", 20), branch("BAT", "hub", 0), branch("hub", "logic", 5)],
    )
    result = harness_tree_solve(req)
    assert result["total_current_a"] == 25 and result["total_conductor_mm"] == 6000
    assert result["loss_w"] == pytest.approx(21)
    assert result["schedule"][1]["voltage_v"] == pytest.approx(11.1)
    assert result["checks_failed"] == [
        {"device": "hub", "reason": "protection_current"},
        {"device": "motor", "reason": "low_voltage"},
    ]
    req.feeds[1].parent = "motor"
    with pytest.raises(ValueError, match="cycle"):
        harness_tree_solve(req)


def test_nonlinear_path_survives_edit(tmp_path, monkeypatch):
    from mccad.change import preview
    from mccad.revisions import Write, commit
    from mccad.sketch import SketchSolve, solve

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    pts = list("abcd")
    segments = [{"kind": "line", "start": a, "end": b} for a, b in zip(pts, "bcda", strict=True)]
    constraints = {
        "base_x": {"kind": "x", "point": "a", "value": 0},
        "base_y": {"kind": "y", "point": "a", "value": 0},
        "level": {"kind": "horizontal", "first": "a", "second": "b"},
        "width": {"kind": "distance", "first": "a", "second": "b", "value": 60},
        "height": {"kind": "distance", "first": "b", "second": "c", "value": 35},
        "corner": {
            "kind": "angle",
            "first": "a",
            "second": "b",
            "third": "b",
            "fourth": "c",
            "degrees": 90,
        },
        "top": {"kind": "parallel", "first": "c", "second": "d", "third": "a", "fourth": "b"},
        "side": {"kind": "perpendicular", "first": "a", "second": "d", "third": "a", "fourth": "b"},
    }

    def solve_case(cs):
        return solve(
            SketchSolve(
                profile="path",
                z={"value": 0, "unit": "mm"},
                height={"value": 5, "unit": "mm"},
                path={"points": pts, "segments": segments},
                driver={
                    "seed_mm": {"a": [0, 0], "b": [54, 2], "c": [54, 28], "d": [1, 30]},
                    "constraints": cs,
                },
            )
        )

    result = solve_case(constraints)
    assert result["status"] == "solved" and result["coordinates_mm"]["d"] == [0, 35]
    assert (
        solve_case({k: v for k, v in constraints.items() if k != "height"})["degrees_of_freedom"]
        == 1
    )
    assert (
        solve_case(constraints | {"clash": {"kind": "x", "point": "b", "value": 5}})["status"]
        == "unresolved"
    )
    source = {
        "kind": "custom.v1",
        "sketch_drivers": {"base": result["driver"]},
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {"base": result["feature"]},
            "parts": {"plate": {"body": "base", "density_kg_m3": 2700}},
            "occurrences": {"body": {"part": "plate", "origin": [0, 0, 0]}},
        },
    }
    previous = commit(Write(project="bracket", key="start", source=source))
    edit = preview(
        Write(
            project="bracket",
            key="edit",
            base=previous["revision"],
            operations=[
                {
                    "op": "sketch.dimension",
                    "id": "base",
                    "dimension": "width",
                    "value": {"value": 75, "unit": "mm"},
                }
            ],
        )
    )
    assert edit["can_commit"]
    solid = cq.importers.importStep(str(tmp_path / "v2" / edit["run"] / "assembly.step")).val()
    assert solid.Volume() == pytest.approx(75 * 35 * 5)


def test_grid_materials_and_rejections(tmp_path):
    from examples.native_grid import request

    async def exercise():
        spec = request()
        spec["trial_budget"] = 4
        spec["parallel_trials"] = 2
        for axis in spec["requirement"]["axes"]:
            axis["values_mm"] = [axis["target_mm"]]
        spec["requirement"]["axes"][-1]["values_mm"] = [44, 54]
        async with workspace(tmp_path, None) as call:
            session = await call(
                "agent_session_start",
                {
                    "project": spec["project"],
                    "brief": "Fit plates with 4 mm clearance. Maximum 80 g.",
                },
            )

            async def run(name, **kwargs):
                return await call(
                    "agent_session_tool",
                    {"session": session["session"], "tool": name, "arguments": kwargs},
                )

            definition = await run("study_define", request=spec)
            job = await run("study_submit", request={"definition": definition["handle"]})
            for _ in range(3):
                result = await run("job_status", request={"job": job["job"]}, wait_s=30)
                if result["state"] == "complete":
                    break
            data = result["result"]
            handle = data["handle"]
            assert data["study"]["verified"] == 2 and data["study"]["exact_attempts"] == 4
            rejected = await run("study_results", request={"handle": handle, "view": "rejected"})
            assert rejected["total"] == 2 and all(
                "interferences" in r["exact"]["failed"] for r in rejected["rows"]
            )
            with pytest.raises(RuntimeError):
                await run(
                    "study_materialize",
                    request={"handle": handle, "candidate": rejected["rows"][0]["id"]},
                    label="failed",
                )
            await run(
                "set_brief_checks",
                contract={
                    "checks": [
                        {"kind": "mass", "label": "mass", "minimum": 0, "maximum": 80},
                        {
                            "kind": "occurrence_gap",
                            "label": "gap",
                            "minimum": 4,
                            "maximum": 20,
                            "first": "front",
                            "second": "rear",
                        },
                    ]
                },
            )
            winners = await run(
                "study_results", request={"handle": handle, "view": "verified_frontier"}
            )
            assert winners["total"] == 1 and winners["rows"][0]["architecture"] == "three_hole"
            option = await run(
                "study_materialize",
                request={"handle": handle, "candidate": data["study"]["chosen"]},
                label="best",
            )
            assert option["ready"] and len(option["brief_checks"]["checks"]) == 3
            again = await call(
                "agent_session_start",
                {
                    "project": spec["project"],
                    "brief": "Revise the chosen model",
                    "viewed": option["handle"],
                },
            )
            attached = await call(
                "agent_session_tool",
                {"session": again["session"], "tool": "revision_read", "arguments": {}},
            )
            assert attached["draft"]["preview_revision"] == option["revision"]
            assert (
                attached["draft"]["metadata"]["materials"]["parts"]["plate"]["material"]["id"]
                == "6061_t6"
            )
            await call(
                "change_commit",
                {
                    "project": spec["project"],
                    "preview": option["handle"],
                    "revision": option["revision"],
                },
            )
            with pytest.raises(RuntimeError):
                await run("revision_read")

    asyncio.run(exercise())


def test_missing_vendor_checks_block_approval(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mccad.change import missing_evidence

    monkeypatch.setattr(
        "mccad.revisions.read",
        lambda _: {"source": {"swerve": {"outfit": True, "include_vendor_step": True}}},
    )
    required = missing_evidence(
        SimpleNamespace(project="drive", base="e" * 64, branch="main"), None, tmp_path
    )
    assert set(required) == {
        "electrical.json",
        "drawing-check.json",
        "wiring.csv",
        "vendor-fit.json",
        "loads.json",
    }


def test_desktop_and_headless_inventory(tmp_path):
    import csv
    import os
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with open("contracts/mcp-roadmap.csv") as f:
        registry = list(csv.DictReader(f))

    async def exercise():
        for desktop in [False, True]:
            allowed = {"available", "desktop_only"} if desktop else {"available"}
            expected = {row["tool"] for row in registry if row["status"] in allowed}
            server = StdioServerParameters(
                command=sys.executable,
                args=["-m", "mccad.mcp"],
                env={**os.environ, "MCCAD_OUT": str(tmp_path), "MCCAD_DESKTOP": str(int(desktop))},
            )
            async with stdio_client(server) as streams, ClientSession(*streams) as session:
                await session.initialize()
                advertised = {tool.name for tool in (await session.list_tools()).tools}
                caps = await session.call_tool("workspace_capabilities", {"request": {}})
                assert advertised == expected == set(caps.structuredContent["tools"])

    asyncio.run(exercise())


def test_grid_updates_shared_bound_parameters(tmp_path, monkeypatch):
    from examples.configuration_fixture import matching_plates, settings
    from mccad.native_grid import trial_intent
    from mccad.revisions import Write, commit, prepare

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    source = matching_plates()
    original = commit(
        Write(
            project="bound",
            key="first",
            source=source,
            metadata=settings() | {"active_configuration": "service"},
        )
    )
    spec = StudyDefinition(
        project="bound",
        base=original["revision"],
        requirement={
            "kind": "native_grid.v1",
            "templates": {"paired": source},
            "axes": [
                {
                    "op": "sketch.dimension",
                    "id": "outline",
                    "dimension": "width",
                    "values_mm": [50, 55],
                    "target_mm": 55,
                    "scale_mm": 5,
                }
            ],
            "max_mass_g": 100,
        },
    )
    trial = next(spec.requirement.candidates())
    settings = trial_intent(spec, trial.parameters)
    generated, _ = prepare(spec.requirement.source(trial), metadata=settings.model_dump())
    assert settings.parameters["plate_width"].value == 48
    assert settings.effective_parameters()["plate_width"].value == 50
    assert [generated.graph["features"][key]["size"][0] for key in ["outline", "rear_outline"]] == [
        50,
        50,
    ]

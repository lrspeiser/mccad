import asyncio
import json
import math

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient

from examples.feature_stack import PROJECT, fixture_source, run
from mccad.http import app
from mccad.revisions import Read, read
from tests.test_desktop_chat import run_chat


def test_stack_native_plan_preview_and_inspector(tmp_path, monkeypatch):
    trace = asyncio.run(run(tmp_path))
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "fixture-token")
    assert trace["blocked"]["status"] == "invalid"
    assert (
        "screw_seats requires the earlier enabled step raise_top" in trace["blocked"]["diagnostic"]
    )
    assert trace["square"]["can_commit"] and trace["beveled"]["can_commit"]
    assert trace["plan"]["proposed_revision"] == trace["beveled"]["revision"]
    assert "feature.mirror" in trace["beveled"]["changed"]
    tree = {node["id"]: node for node in trace["tree"]["nodes"]}
    assert tree["feature.plate.screw_seats"]["depends_on"] == [
        "feature.plate.edges",
        "feature.plate.raise_top",
    ]
    final = trace["final"]
    root = tmp_path / "v2" / final["run"]
    proof = json.loads((root / "properties.json").read_text())["feature_stacks"]["plate"]
    assert [step["kind"] for step in proof] == ["fuse", "chamfer", "drill"]
    assert proof[2]["top_z_mm"] == pytest.approx(12)
    assert len(proof[2]["centers_mm"]) == 4
    solids = cq.importers.importStep(str(root / "assembly.step")).solids().vals()
    assert len(solids) == 2 and all(solid.isValid() for solid in solids)
    expectation = 64 * 42 * 12 - 4 * (0.5 * 2**2 * 12 + math.pi * (3**2 * 8 + 5.5**2 * 4))
    assert [solid.Volume() for solid in solids] == pytest.approx([expectation] * 2)
    assert sorted(solid.BoundingBox().xmax for solid in solids) == pytest.approx([-5, 69])
    base = read(Read(project=PROJECT))["revision"]

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://localhost",
            headers={"authorization": "Bearer fixture-token"},
        ) as http:
            page = (
                (
                    await http.post(
                        "/v2/model/tree", json={"project": PROJECT, "revision": base, "limit": 2}
                    )
                )
                .raise_for_status()
                .json()
            )
            assert page["next_cursor"] == 2 and len(page["nodes"]) == 2
            second = (
                (
                    await http.post(
                        "/v2/model/tree",
                        json={"project": PROJECT, "revision": base, "limit": 2, "cursor": 2},
                    )
                )
                .raise_for_status()
                .json()
            )
            assert not {node["id"] for node in page["nodes"]}.intersection(
                node["id"] for node in second["nodes"]
            )
            # A syntactically valid reference to the old top plane must stop at exact preview.
            seat = fixture_source()["graph"]["features"]["plate"]["steps"][1]["operation"]
            request = {
                "project": PROJECT,
                "base": base,
                "key": "wrong-datum",
                "operations": [
                    {
                        "op": "feature.step.replace",
                        "id": "plate",
                        "step": "screw_seats",
                        "value": seat | {"datum": "base"},
                    }
                ],
            }
            planned = (await http.post("/v2/features/plan", json=request)).raise_for_status().json()
            assert planned["status"] == "compiled"
            denied = await http.post("/v2/changes/preview", json=request)
            assert denied.status_code == 422 and "TOP_REFERENCE_MOVED" in denied.text

    asyncio.run(exercise())
    assert read(Read(project=PROJECT))["revision"] == base

    turn = "3" * 32
    events = run_chat(
        {
            "action": "feature",
            "turn": turn,
            "context": {"project": PROJECT, "base": base},
            "edit": {
                "op": "feature.suppress",
                "id": "plate",
                "step": "screw_seats",
                "suppressed": True,
            },
            "label": "Suppress screw seats",
        }
    )
    option = next(event["option"] for event in events if event["event"] == "option")
    assert option["ready"] and read(Read(project=PROJECT))["revision"] == base
    applied = run_chat({"action": "apply", "turn": turn, "option": option["id"]})
    assert any(event["event"] == "published" for event in applied)
    stages = read(Read(project=PROJECT))["source"]["graph"]["features"]["plate"]["steps"]
    assert stages[-1]["id"] == "screw_seats" and stages[-1]["suppressed"]


def test_counterbore_limits_and_reorder_is_atomic():
    from mccad.revisions import Write, compile_model, edit_stack

    graph = fixture_source()["graph"]
    feature = graph["features"]["plate"]
    raw = {
        "project": PROJECT,
        "base": "a" * 64,
        "key": "duplicates",
        "operations": [{"op": "feature.reorder", "id": "plate", "steps": ["edges", "edges"]}],
    }
    with pytest.raises(ValueError, match="STACK_ORDER"):
        edit_stack(feature, Write.model_validate(raw).operations[0])
    assert [step["id"] for step in feature["steps"]] == ["raise_top", "screw_seats", "edges"]
    feature["steps"][1]["operation"]["pattern"]["pitch"][0] = 10
    with pytest.raises(ValueError, match="HOLE_PATTERN_PITCH"):
        compile_model(graph)

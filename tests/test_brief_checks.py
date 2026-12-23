import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_desktop_chat import run_chat

from mccad.brief_checks import scope_for
from mccad.packages import save

INCIDENT = Path(__file__).parent / "fixtures" / "switch_cover_flat_plate.json"


def stage(tmp_path, scope, contract, plate=None):
    turn = uuid4().hex
    path = tmp_path / "desktop" / "chats" / turn
    path.mkdir(parents=True)
    save(path, "context.json", {"project": "brief-test"})
    save(path, "brief-scope.json", scope.model_dump())

    async def exercise():
        command = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.chat_tools", turn],
            env=dict(os.environ),
        )
        async with stdio_client(command) as channel, ClientSession(*channel) as session:
            await session.initialize()
            if contract:
                arguments = {"contract": {"checks": contract}}
                recorded = await session.call_tool("set_brief_checks", arguments)
                assert not recorded.isError, recorded.content
                assert recorded.structuredContent["labels"] == [
                    check["label"] for check in contract
                ]
                duplicate = await session.call_tool("set_brief_checks", arguments)
                assert duplicate.isError
            if plate is None:
                result = await session.call_tool(
                    "change_preview",
                    {
                        "request": {
                            "project": "brief-test",
                            "key": "incident",
                            "source": json.loads(INCIDENT.read_text()),
                        },
                        "label": "Ready to print coat hanger",
                    },
                )
            else:
                result = await session.call_tool("plate_preview", plate)
            assert not result.isError, result.content
            return result.structuredContent

    return turn, asyncio.run(exercise())


def test_actual_failed_light_switch_cover_cannot_be_applied(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    scope = scope_for(
        [
            "Make a light switch cover with a hanger for clothes built in.",
            "A 3D-printed PLA cover for a US single switch. The integral hook should hold a coat.",
        ]
    )
    # Even a bogus contract that only checks the flat plate's width cannot override the request.
    turn, option = stage(
        tmp_path,
        scope,
        [{"kind": "span", "label": "Width", "axis": "x", "minimum": 79.9, "maximum": 80.1}],
    )
    assert option["ready"] is False
    report = option["brief_checks"]
    assert report["status"] == "failed"
    statuses = {row["label"]: row["status"] for row in report["checks"]}
    assert statuses == {
        "STEP solid geometry": "passed",
        "Width": "passed",
        "Integral clothes hanger": "failed",
        "Switch and mounting fit": "failed",
        "Switch access and travel": "unverified",
        "Electrical enclosure fit": "unverified",
        "Coat load and mounting capacity": "unverified",
        "PLA material assignment": "failed",
    }

    bundle = tmp_path / "v2" / option["id"]
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert report["step_sha256"] == manifest["sha256"]["assembly.step"]
    assert manifest["brief_checks"] == report

    # A UI or receipt claiming readiness cannot override server-side signed evidence.
    directory = tmp_path / "desktop" / "chats" / turn
    receipt = directory / f"option-{option['id']}.json"
    receipt.write_text(json.dumps(json.loads(receipt.read_text()) | {"ready": True}))
    request = {"action": "apply", "turn": turn, "option": option["id"]}
    for proof in (True, False):
        if not proof:
            # Simulate a preview that was generated before the gate was added.
            (directory / "brief-scope.json").unlink()
        events = run_chat(request)
        assert any("BRIEF_CHECKS" in e["text"] for e in events if e["event"] == "error")
        assert not any(e["event"] == "accepted" for e in events)


def test_general_cad_contract_measures_actual_size_and_bore(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    plate = {
        "label": "Dimensioned plate",
        "width_mm": 80,
        "depth_mm": 45,
        "thickness_mm": 8,
        "hole_mm": 6,
    }
    scope = scope_for(["An 80 × 45 × 8 mm plate with a centered 6 mm through hole"])
    checks = [
        {
            "kind": "engineering",
            "label": "One printable solid",
            "metric": "step_verified_solids",
            "operator": "==",
            "limit": 1,
        },
        {"kind": "span", "label": "Width", "axis": "x", "minimum": 79.99, "maximum": 80.01},
        {
            "kind": "through_bore",
            "label": "Centered through-hole",
            "center_mm": [40, 22.5],
            "minimum": 5.99,
            "maximum": 6.01,
        },
    ]
    turn, option = stage(tmp_path, scope, checks, plate)
    assert option["ready"] is True
    assert option["brief_checks"]["status"] == "passed"

    count = option["brief_checks"]["checks"][1]
    assert count["label"] == "One printable solid"
    assert "1 == 1" in count["detail"] and ".step" in count["detail"]
    _, mismatch = stage(tmp_path, scope, [checks[0] | {"limit": 2}], plate)
    assert mismatch["ready"] is False
    assert mismatch["brief_checks"]["checks"][1]["status"] == "failed"

    _, wrong = stage(tmp_path, scope, checks, plate | {"hole_mm": 8})
    assert wrong["ready"] is False
    assert wrong["brief_checks"]["checks"][-1]["status"] == "failed"

    _, open_review = stage(tmp_path, scope, None, plate)
    assert open_review["ready"] is False
    assert open_review["brief_checks"]["status"] == "unverified"

    applied = run_chat({"action": "apply", "turn": turn, "option": option["id"]})
    assert any(row["event"] == "published" for row in applied)

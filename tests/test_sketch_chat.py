"""Draw, question, answer, regenerate and mark up through the public agent interfaces."""

import asyncio
import base64
import io
import json

import cadquery as cq
import pytest
from PIL import Image
from starlette.testclient import TestClient

from examples.project_transfer import workspace
from mccad.http import app
from mccad.sketch_chat import SketchInput, SketchRef, sketch_read, sketch_submit

INK = {
    "project": "ink-case",
    "width": 500,
    "height": 300,
    "strokes": [
        {"tool": "box", "points": [[60, 40], [440, 260]]},
        {"tool": "oval", "color": "green", "points": [[225, 125], [275, 175]]},
    ],
}


def test_session_sketch(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test")

    async def run():
        async with workspace(tmp_path, None) as call:
            item = await call("sketch_submit", INK)
            scope = {"project": INK["project"], "sketch": item["sketch"]}
            ink = await call("sketch_read", scope)
            assert ink["strokes"][1] == INK["strokes"][1]

            async def session(brief, **options):
                result = await call("agent_session_start", scope | {"brief": brief} | options)

                async def tool(name, **params):
                    return await call(
                        "agent_session_tool",
                        {"session": result["session"], "tool": name, "arguments": params},
                    )

                return result["session"], tool

            _, tool = await session("100 mm wide spacer")
            prompt = "How thick?"
            question = {"prompt": prompt, "suggestion": "4 mm", "alternatives": ["8 mm"]}
            with pytest.raises(RuntimeError):
                await tool("clarify_design", questions=[question])
            checks = [
                {"kind": "span", "axis": "x", "minimum": 99.9, "maximum": 100.1, "label": "Width"}
            ]
            await tool("set_brief_checks", contract={"checks": checks})
            draft = await tool("sketch_preview", label="Thin", width_mm=100, thickness_mm=4)
            assert draft["image_check"] and draft["ready"]
            await tool("clarify_design", questions=[question])
            with pytest.raises(RuntimeError):
                await tool("clarify_design", questions=[question])
            await call(
                "workflow_decision",
                {"project": INK["project"], "expected_prompt": prompt, "answer": "8 mm"},
            )
            token, revised = await session("100 mm wide spacer, 8 mm thick", viewed=draft["handle"])
            checks.append(
                {
                    "kind": "span",
                    "axis": "z",
                    "minimum": 7.99,
                    "maximum": 8.01,
                    "label": "Thickness",
                }
            )
            await revised("set_brief_checks", contract={"checks": checks})
            choice = await revised("sketch_preview", label="Thick", width_mm=100, thickness_mm=8)
            assert choice["ready"] and choice["revision"] != draft["revision"]
            assert choice["mass_g"] == pytest.approx(2 * draft["mass_g"])
            for preview, height in [(draft, 4), (choice, 8)]:
                shape = cq.importers.importStep(
                    str(tmp_path / "v2" / preview["id"] / "assembly.step")
                ).val()
                assert shape.isValid() and shape.BoundingBox().zlen == pytest.approx(height)
            await call(
                "agent_session_handoff",
                {"session": token, "options": [choice["id"]], "title": "Spacer"},
            )
            handoff = tmp_path / "desktop" / "conversations" / INK["project"] / "main.json"
            assert json.loads(handoff.read_bytes())["sketch"] == item["sketch"]
            return choice

    choice = asyncio.run(run())
    png = io.BytesIO()
    Image.new("RGB", (500, 300), "gray").save(png, "PNG")
    mark = INK | {
        "viewed_run": choice["id"],
        "background_png": base64.b64encode(png.getvalue()).decode(),
        "strokes": [{"tool": "arrow", "color": "red", "points": [[48, 40], [260, 151]]}],
    }
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:

        def submit(payload):
            return client.post("/v2/sketch/submit", json=payload)

        assert submit(mark | {"project": "other"}).status_code >= 400
        assert submit(mark | {"width": 600}).status_code >= 400
        response = submit(mark)
        assert response.status_code == 200, response.text
        handle = response.json()["sketch"]
        response = client.post(
            "/v2/sketch/read",
            json={"project": INK["project"], "sketch": handle, "include_png": True},
        )
        picture = Image.open(io.BytesIO(base64.b64decode(response.json()["png"])))
        assert picture.getpixel((260, 151)) == (226, 58, 41)
        assert picture.getpixel((0, 0)) == (128, 128, 128)


def test_bad_ink(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    for invalid in [
        {"strokes": []},
        {"width": 100},
        {"background_png": "bogus"},
        {"viewed_run": "f" * 32},
        {"strokes": [{"tool": "pen", "points": [[77, 66], [77, 66]]}]},
    ]:
        with pytest.raises(ValueError):
            sketch_submit(SketchInput(**(INK | invalid)))
    handle = sketch_submit(SketchInput(**INK))["sketch"]
    with pytest.raises(ValueError, match="original project"):
        sketch_read(SketchRef(project="other", sketch=handle))
    image = tmp_path / "desktop" / "sketches" / handle.split(".")[0] / "view.png"
    image.write_bytes(b"changed")
    with pytest.raises(ValueError, match="modified"):
        sketch_read(SketchRef(project=INK["project"], sketch=handle))


@pytest.mark.parametrize("multiple", [False, True])
def test_conversation_tokens(tmp_path, monkeypatch, multiple):
    """No sign-in in CI. Exercise the real turn protocol up to the provider boundary."""
    import subprocess

    from mccad.chat_tools import turn_path
    from mccad.sketch_chat import SketchTurn, sketch_chat

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    sketch = sketch_submit(SketchInput(**INK))["sketch"]
    request = SketchTurn(project=INK["project"], sketch=sketch, text="Draft the sketch.")
    prompts = []

    def turn(command, **kwargs):
        payload = json.loads(kwargs["input"])
        assert payload["provider"] == "codex" and payload["context"]["sketch"] == sketch
        prompts.append(payload)
        folder = turn_path(payload["turn"])
        folder.mkdir(parents=True)
        receipt = {"id": "a" * 32, "revision": "b" * 64}
        (folder / ("option-" + receipt["id"] + ".json")).write_text(json.dumps(receipt))
        if multiple:
            second = {"id": "c" * 32, "revision": "d" * 64}
            (folder / ("option-" + second["id"] + ".json")).write_text(json.dumps(second))
        return subprocess.CompletedProcess(
            command,
            0,
            stdout='{"event":"iteration","checkpoint":{"phase":"fit"}}\n{"event":"done"}\n',
        )

    monkeypatch.setattr(subprocess, "run", turn)
    first = sketch_chat(request)
    assert not first["applied"] and first["iterations"] == [{"phase": "fit"}]
    follow = request.model_copy(
        update={"continuation": first["continuation"], "text": "Change width."}
    )
    if multiple:
        with pytest.raises(ValueError, match="Select a preview"):
            sketch_chat(follow)
        follow = follow.model_copy(update={"option": first["options"][1]["id"]})
    with pytest.raises(ValueError, match="question"):
        sketch_chat(follow.model_copy(update={"answer_question": "Stale question"}))
    with pytest.raises(ValueError, match="same sketch"):
        sketch_chat(
            follow.model_copy(update={"sketch": sketch_submit(SketchInput(**INK))["sketch"]})
        )
    sketch_chat(follow)
    assert prompts[-1]["candidate"]["turn"] == prompts[0]["turn"]
    assert prompts[-1]["candidate"]["option"] == ("c" if multiple else "a") * 32
    assert prompts[-1]["history"][0]["content"] == request.text
    assert len(prompts) == 2
    (turn_path(prompts[0]["turn"]) / "dialogue.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        sketch_chat(follow)
    monkeypatch.setenv("MCCAD_TEAM", "1")
    with pytest.raises(ValueError, match="local workspace"):
        sketch_chat(request)

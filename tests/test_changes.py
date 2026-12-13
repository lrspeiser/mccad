import asyncio
import json
import math
import os
import sys

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mccad.http import app


def dimensions(values):
    return [
        {"dimension": name, "value": {"value": value, "unit": unit}} for name, value, unit in values
    ]


def test_blank_sketch_to_reviewed_step(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "fixture-bytes")
    project = "fixture"
    sketch = {
        "profile": "rectangle",
        "z": {"value": 0, "unit": "mm"},
        "height": {"value": 6, "unit": "mm"},
    }
    rectangle = [("x", 10, "mm"), ("y", 5, "mm"), ("width", 2, "in"), ("depth", 30, "mm")]

    def approval(candidate):
        return {
            "preview": candidate["handle"],
            "project": project,
            "revision": candidate["revision"],
        }

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with (
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://localhost",
                headers={"authorization": "Bearer fixture-bytes"},
            ) as http,
            stdio_client(params) as streams,
            ClientSession(*streams) as mcp,
        ):
            await mcp.initialize()

            async def call(tool, req):
                result = await mcp.call_tool(tool, {"request": req})
                assert not result.isError, result.content
                return result.structuredContent

            free = await call("sketch_solve", dict(sketch, constraints=dimensions(rectangle[:2])))
            assert free["status"] == "underconstrained"
            assert free["free_dimensions"] == ["width", "depth"]
            conflicting = dimensions([*rectangle, ("width", 51, "mm")])
            issue = await call("sketch_solve", dict(sketch, constraints=conflicting))
            assert issue["status"] == "inconsistent"
            assert issue["conflicts"] == [{"dimension": "width", "constraints": [2, 4]}]

            plate = await call("sketch_solve", dict(sketch, constraints=dimensions(rectangle)))
            assert plate["degrees_of_freedom"] == 0
            assert plate["feature"]["size"] == [50.8, 30]
            bore = await call(
                "sketch_solve",
                {
                    "profile": "circle",
                    "constraints": dimensions(
                        [("x", 25, "mm"), ("y", 15, "mm"), ("radius", 3, "mm")]
                    ),
                    "height": {"value": 8, "unit": "mm"},
                    "z": {"value": -1, "unit": "mm"},
                },
            )
            graph = {
                "version": "model.v1",
                "unit": "mm",
                "features": {
                    "profile": plate["feature"],
                    "bore": bore["feature"],
                    "part": {"op": "cut", "stock": "profile", "tool": "bore"},
                },
                "parts": {"plate": {"body": "part", "density_kg_m3": 2700}},
                "occurrences": {
                    "left": {"part": "plate", "origin": [0, 0, 0]},
                    "right": {"part": "plate", "origin": [70, 0, 0]},
                },
            }
            draft = await call(
                "change_preview",
                {
                    "project": project,
                    "key": "initial",
                    "source": {"kind": "custom.v1", "graph": graph},
                },
            )
            assert (await http.post("/v2/read", json={"project": project})).status_code == 404
            assert draft["status"] == "preview" and draft["can_commit"]
            assert "assembly.glb" in draft["sha256"]
            base = (
                (await http.post("/v2/changes/commit", json=approval(draft)))
                .raise_for_status()
                .json()
            )

            width = {
                "op": "sketch.dimension",
                "id": "profile",
                "dimension": "width",
                "value": {"unit": "mm", "value": 75},
            }
            edit = {
                "project": project,
                "base": base["revision"],
                "key": "wider",
                "operations": [width],
            }
            clashing = await call("change_preview", edit)
            assert clashing["issues"][0]["occurrences"] == ["left", "right"]
            assert clashing["issues"][0]["volume_mm3"] == pytest.approx(900)
            assert (
                await http.post("/v2/changes/commit", json=approval(clashing))
            ).status_code == 409
            repair = {"op": "occurrence.place", "id": "right", "origin_mm": [90, 0, 0]}
            passing = (
                (
                    await http.post(
                        "/v2/changes/preview",
                        json=dict(edit, key="repaired", operations=[width, repair]),
                    )
                )
                .raise_for_status()
                .json()
            )
            alt = await call(
                "change_preview",
                dict(
                    edit, key="offsetmore", operations=[width, dict(repair, origin_mm=[95, 0, 0])]
                ),
            )
            assert passing["can_commit"] and alt["can_commit"]
            assert passing["revision"] != alt["revision"]

            tampered = dict(approval(passing), revision=alt["revision"])
            assert (await http.post("/v2/changes/commit", json=tampered)).status_code == 409
            chosen = await call("change_commit", approval(passing))
            assert chosen["revision"] == passing["revision"]
            assert await call("change_commit", approval(passing)) == chosen
            stale = await http.post("/v2/changes/commit", json=approval(alt))
            assert stale.status_code == 409 and "STALE_BASE" in stale.json()["error"]
            assert (
                await call("revision_read", {"project": project, "revision": base["revision"]})
                == base
            )
            return await call(
                "revision_build", {"project": project, "revision": chosen["revision"]}
            )

    exported = asyncio.run(exercise())
    path = tmp_path / "v2" / exported["run"]
    display = json.loads((path / "viewer-check.json").read_text())
    assert display["occurrences"] == 2
    assert display["step_sha256"] == exported["sha256"]["assembly.step"]
    solids = cq.importers.importStep(str(path / "assembly.step")).solids().vals()
    bounds = sorted(solid.BoundingBox().xmin for solid in solids)
    assert bounds == pytest.approx([10, 100])
    assert sum(solid.Volume() for solid in solids) == pytest.approx(12 * (75 * 30 - math.pi * 9))

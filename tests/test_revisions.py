import asyncio
import base64
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from kiutils.board import Board
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.enclosure import Enclosure, Grid, estimates, sweep
from mccad.http import app
from mccad.packages import Artifact, ConflictFile, artifact, materialize
from mccad.revisions import Conflict, Materialize, Missing, Read, Write, commit, read

BASE = {"project": "test", "key": "first", "source": {"kind": "enclosure.v1"}}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "test-only")


def move(parent, x=25.4, unit="mm", key="move"):
    return {
        "project": "test",
        "base": parent["revision"],
        "key": key,
        "operations": [
            {"op": "parameter.set", "id": "port_x_mm", "value": {"unit": unit, "value": x}}
        ],
    }


def test_compiler_schema():
    exe = Path("target/release/mccad-model")
    result = subprocess.check_output([str(exe), "--schema"], text=True)
    assert json.loads(result) == json.loads(Path("contracts/model.json").read_text())


def test_history():
    a = commit(Write(**BASE))
    cmd = Write(**move(a, 1, "in"))
    b = commit(cmd)
    assert b["source"]["port_x_mm"] == 25.4
    assert {"part.base", "part.lid", "occurrence.j1", "electronics.pcb"} <= set(b["changed"])
    assert not {"part.pcb", "electronics.dc", "analysis.thermal"} & set(b["changed"])
    with pytest.raises(Conflict, match="KEY_REUSED"):
        commit(Write(**move(a, 26)))
    with pytest.raises(Conflict, match="STALE_BASE"):
        commit(Write(**move(a, key="old")))
    c = commit(
        Write(
            project="test",
            base=b["revision"],
            key="dc",
            operations=[{"op": "divider.set", "value": "pair-1k"}],
        )
    )
    assert set(c["changed"]) == {"electronics.pcb", "analysis.thermal", "electronics.dc"}
    assert commit(cmd) == b
    assert read(Read(project="test", revision=a["revision"])) == a
    assert read(Read(project="test")) == c
    with pytest.raises(Missing):
        read(Read(project="other", revision=a["revision"]))


def test_serialized_writes():
    a = commit(Write(**BASE))

    def attempt(i):
        try:
            return commit(Write(**move(a, 22 + i, key=f"move{i}")))
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        winners = [r for r in pool.map(attempt, range(4)) if r is not None]
    assert winners == [read(Read(project="test"))]


def test_failed_patch_is_atomic():
    a = commit(Write(**BASE))
    with pytest.raises(ValidationError):
        Write(**move(a, 1, "kg"))
    with pytest.raises(ValueError, match="J1_INTERFERENCE"):
        cmd = move(a)
        cmd["operations"] += move(a, 11)["operations"]
        commit(Write(**cmd))
    with pytest.raises(ValueError, match="OPENING_MARGIN"):
        commit(
            Write(
                project="test",
                key="fail",
                base=a["revision"],
                source={"kind": "enclosure.v1", "clearance_mm": 0.1},
            )
        )
    assert read(Read(project="test")) == a
    assert commit(Write(**move(a)))["parent"] == a["revision"]


def test_grid():
    a = sweep(Enclosure(), Grid())
    assert (a["evaluated"], a["feasible"], a["front_count"]) == (256, 40, 6)
    assert a["selected"]["mass_g"] == pytest.approx(46.1665975)
    low = Enclosure(film_w_m2k=6.75)
    assert sweep(low, Grid())["selected"] is None
    assert sweep(low, Grid(heights_mm=[26, 28, 30, 32]))["feasible"] == 60
    with pytest.raises(ValueError):
        Grid(widths_mm=[84, 84])
    with pytest.raises(ValueError):
        Grid(widths_mm=list(range(16)), depths_mm=list(range(16)), heights_mm=list(range(16)))


def test_generic_edit_and_overlap(tmp_path):
    src = json.loads(Path("examples/block.json").read_text())
    a = commit(Write(project="test", key="one", source=src))

    def change(id, value):
        return Write(
            project="test",
            key="two",
            base=a["revision"],
            operations=[{"op": "feature.replace", "id": id, "value": value}],
        )

    with pytest.raises(ValueError, match="CYCLE"):
        commit(change("drilled", {"op": "cut", "stock": "drilled", "tool": "drill"}))
    b = commit(
        change("drill", {"op": "cylinder", "origin": [10, 10, -1], "radius": 4, "height": 7})
    )
    assert "feature.blank" not in b["changed"]
    assert "occurrence.second" in b["changed"]
    src = b["source"]
    src["graph"]["occurrences"]["second"]["origin"] = [18, 0, 0]
    c = commit(Write(project="test", base=b["revision"], key="three", source=src))
    out = materialize(Materialize(project="test", revision=c["revision"]))
    assert out["warnings"] == ["SOLID_INTERFERENCE"]
    path = tmp_path / "v2" / out["run"]
    prop = json.loads((path / "properties.json").read_text())
    assert prop["interferences"][0]["volume_mm3"] == pytest.approx(200)
    assert prop["center_mm"] == pytest.approx([19, 10, 2.5])
    assert prop["mass_g"] == pytest.approx(2 * (400 - math.pi * 16) * 5 * 0.0027)


def test_http_edit_and_signed_retrieval(tmp_path):
    async def exercise():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
            assert (await c.post("/v2/revisions", json=BASE)).status_code == 401
            c.headers["authorization"] = "Bearer test-only"
            a = (await c.post("/v2/revisions", json=BASE)).raise_for_status().json()
            b = (await c.post("/v2/revisions", json=move(a, 24000, "um"))).raise_for_status().json()
            assert (await c.post("/v2/revisions", json=move(a, key="stale"))).status_code == 409
            assert (await c.post("/v2/revisions", json=move(b, 10, key="bad"))).status_code == 422
            assert (await c.post("/v2/read", json={"project": "test"})).json() == b
            assert (await c.post("/v2/sweep", json={"project": "test"})).json()["evaluated"] == 256
            spice = bool(shutil.which("ngspice"))
            manifest = (
                (
                    await c.post(
                        "/v2/build",
                        json={"project": "test", "revision": b["revision"], "verify_spice": spice},
                    )
                )
                .raise_for_status()
                .json()
            )
            assert manifest["warnings"] == ["SURFACE_TEMPERATURE"]
            assert manifest["solids"] == 14
            assert manifest["mass_g"] == pytest.approx(estimates(Enclosure())["mass_g"])
            if spice:
                assert manifest["spice"]["surface_c"] == pytest.approx(manifest["surface_c"])
            data = bytearray()
            req = {"handle": manifest["handle"], "name": "assembly.step", "offset": 0}
            while req["offset"] is not None:
                chunk = (await c.post("/v2/artifact", json=req)).raise_for_status().json()
                data.extend(base64.b64decode(chunk["base64"]))
                req["offset"] = chunk["next_offset"]
            assert hashlib.sha256(data).hexdigest() == manifest["sha256"]["assembly.step"]
            req.update(handle=manifest["handle"][:33] + "f" * 64, offset=0)
            assert (await c.post("/v2/artifact", json=req)).status_code == 404
            return manifest

    manifest = asyncio.run(exercise())
    root = tmp_path / "v2" / manifest["run"]
    props = json.loads((root / "properties.json").read_text())
    assert props["interfaces"]["connector_center_x_mm"] == pytest.approx(38)
    assert props["interfaces"]["board_vertical_insertion"]
    assert not props["interferences"]
    pcb = Board().from_file(str(root / "board.kicad_pcb"))
    assert len(pcb.traceItems) == 4
    assert [p.position.X for p in pcb.footprints[:3]] == [24, 22, 26]
    assert [p.net.name for p in pcb.footprints[0].pads] == ["vin", "sense", "0"]
    assert [p.net.name for p in pcb.footprints[1].pads] == ["vin", "sense"]
    assert [p.net.name for p in pcb.footprints[2].pads] == ["sense", "0"]
    assert all(
        (t.start.X, t.end.X) in [(20, 20.75), (24, 23.25), (23.25, 24.75), (28, 27.25)]
        for t in pcb.traceItems
    )
    assert len(pcb.footprints) == 7
    (root / "assembly.step").write_text("changed")
    with pytest.raises(ConflictFile):
        artifact(Artifact(handle=manifest["handle"], name="assembly.step"))
    (root / "manifest.json").write_text("{}")
    with pytest.raises(Missing):
        artifact(Artifact(handle=manifest["handle"], name="manifest.json"))


def test_mcp_and_http_share_ledger():
    a = commit(Write(**BASE))

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mccad.mcp"], env=dict(os.environ)
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as c:
            await c.initialize()

            async def call(tool, req):
                result = await c.call_tool(tool, {"request": req})
                assert not result.isError, result.content
                return result.structuredContent

            assert await call("design_schema", {}) == json.loads(
                Path("contracts/model.json").read_text()
            )
            assert await call("revision_read", {"project": "test"}) == a
            b = await call("revision_write", move(a, 28))
            assert b == read(Read(project="test"))
            assert (await call("enclosure_sweep", {"project": "test"}))["revision"] == b["revision"]
            # The historical build must still emit the old J1 placement.
            m = await call("revision_build", {"project": "test", "revision": a["revision"]})
            out = await call("artifact_read", {"handle": m["handle"], "name": "properties.json"})
            assert (
                json.loads(base64.b64decode(out["base64"]))["interfaces"]["connector_center_x_mm"]
                == 44
            )

    asyncio.run(exercise())


@pytest.mark.parametrize("family", ["plate", "tee", "channel", "box"])
def test_migrate_carrier(family):
    import cadquery as cq

    from mccad.carrier import carrier_model
    from mccad.revisions import compile_model
    from mccad.solids import evaluate
    from mccad.study import Study, enumerate_parts

    p = next(enumerate_parts(Study(families=[family])))
    area, z, iy = p.section()
    data = compile_model(carrier_model(p, 140))
    graph = data["model"]
    shape = evaluate(graph["features"], data["order"])[graph["parts"]["carrier"]["body"]]
    assert shape.Volume() == pytest.approx(area * 140)
    assert shape.Center().toTuple() == pytest.approx((70, 0, z))
    # Subtract the span contribution from the solid's centroidal y moment.
    assert cq.Shape.matrixOfInertia(shape)[1][1] / 140 - area * 140**2 / 12 == pytest.approx(iy)

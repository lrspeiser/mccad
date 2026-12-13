import asyncio
import base64
import hashlib
import json
import os
import sys

import cadquery as cq
import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from OCP.IGESControl import IGESControl_Writer

from mccad.cad_ingest import ImportCAD, RegisterCAD, import_cad, register
from mccad.http import app
from mccad.revisions import Conflict, Missing


def reference(data, kind):
    return {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "format": kind}


def chunk(ref, data, offset=0):
    return {**ref, "offset": offset, "data_base64": base64.b64encode(data).decode()}


def test_cached_chunk_retries_and_digest_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    data = b"abcdef"
    ref = reference(data, "step")

    with pytest.raises(Conflict, match="UPLOAD_OFFSET"):
        register(RegisterCAD(**chunk(ref, b"def", 3)))
    assert register(RegisterCAD(**chunk(ref, b"abc")))["next_offset"] == 3
    assert register(RegisterCAD(**chunk(ref, b"abc")))["next_offset"] == 3
    with pytest.raises(Conflict, match="UPLOAD_BYTES"):
        register(RegisterCAD(**chunk(ref, b"zzz")))
    with pytest.raises(Missing, match="not been completed"):
        import_cad(ImportCAD(**ref))
    with pytest.raises(Conflict, match="UPLOAD_DIGEST"):
        register(RegisterCAD(**chunk(ref, b"dog", 3)))
    assert register(RegisterCAD(**ref))["next_offset"] == 0
    register(RegisterCAD(**chunk(ref, b"abc")))
    done = register(RegisterCAD(**chunk(ref, b"cdef", 2)))
    assert done["complete"] and done["next_offset"] is None
    assert register(RegisterCAD(**chunk(ref, b"def", 3))) == done


@pytest.mark.parametrize("kind", ["iges", "brep"])
def test_import_unit_evidence(tmp_path, monkeypatch, kind):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    shape = cq.Solid.makeBox(25.4, 10.0, 5.0)
    path = tmp_path / f"probe.{kind}"
    if kind == "iges":
        writer = IGESControl_Writer("IN", 1)
        assert writer.AddShape(shape.wrapped) and writer.Write(str(path))
    else:
        assert shape.exportBrep(str(path))
    data = path.read_bytes()
    ref = reference(data, kind)
    assert register(RegisterCAD(**chunk(ref, data)))["complete"]

    expect = "in" if kind == "iges" else "mm"
    result = import_cad(ImportCAD(**ref, expected_unit=expect))
    assert result["input"]["source_units"] == (["in"] if kind == "iges" else [])
    assert result["input"]["unit_basis"] == ("embedded" if kind == "iges" else "assumed_mm")
    assert result["input"]["geometry_unit"] == "mm"
    assert result["matches"] == 1
    assert result["items"][0]["bounds"][3:] == pytest.approx([25.4, 10.0, 5.0], abs=1e-5)


def test_multifile_step_requires_a_self_contained_export(tmp_path, monkeypatch):
    from cadquery.occ_impl.assembly import toCAF
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    assembly = cq.Assembly(name="Fixture")
    assembly.add(cq.Solid.makeBox(3, 4, 5), name="Link")
    _, doc = toCAF(assembly, True)
    writer = STEPCAFControl_Writer()
    path = tmp_path / "linked.step"
    assert writer.Transfer(doc, STEPControl_AsIs, "part-")
    assert writer.Write(str(path)) == IFSelect_RetDone
    assert len(list(tmp_path.glob("part-*.stp"))) == 1
    data = path.read_bytes()
    ref = reference(data, "step")
    assert register(RegisterCAD(**chunk(ref, data)))["complete"]
    with pytest.raises(ValueError, match="self-contained STEP"):
        import_cad(ImportCAD(**ref))
    assert not (tmp_path / "workspace" / "assemblies" / ref["sha256"]).exists()


def test_uploaded_nested_inch_step_to_edited_ap242(tmp_path, monkeypatch):
    fixture = cq.Assembly(name="Metrology jig")
    slide = cq.Assembly(name="Slide")
    slide.add(cq.Solid.makeBox(25.4, 10, 5), name="Probe", loc=cq.Location((5, 0, 0)))
    fixture.add(slide, loc=cq.Location((25.4, 0, 0)))
    fixture.add(cq.Solid.makeBox(7, 8, 9), name="Datum", loc=cq.Location((0, 20, 0)))
    path = tmp_path / "inch.step"
    fixture.export(str(path), unit="MM", outputUnit="INCH")
    data = path.read_bytes()
    ref = reference(data, "step")
    workspace = tmp_path / "workspace"
    scoped = workspace / "projects" / "lab"
    monkeypatch.setenv("MCCAD_OUT", str(workspace))
    monkeypatch.setenv("MCCAD_PROJECTS", json.dumps({"lab": "test-lab", "other": "test-other"}))
    monkeypatch.setenv("MCCAD_MAX_IMPORT_BYTES", str(len(data) * 2))

    async def exercise():
        upload = f"/v2/uploads/step/{ref['sha256']}"
        headers = {"authorization": "Bearer test-lab"}
        other = {"authorization": "Bearer test-other"}
        stdio = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.mcp"],
            env={**os.environ, "MCCAD_OUT": str(scoped), "MCCAD_DESKTOP": "0"},
        )
        async with (
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as http,
            stdio_client(stdio) as streams,
            ClientSession(*streams) as mcp,
        ):
            await mcp.initialize()

            async def call(tool, request):
                reply = await mcp.call_tool(tool, {"request": request})
                assert not reply.isError, reply.content
                return reply.structuredContent

            async def file_bytes():
                for i in range(0, len(data), 4096):
                    yield data[i : i + 4096]

            assert (await http.put(upload, content=data)).status_code == 401
            assert (await http.put(upload, content=data + b" ", headers=headers)).status_code == 409
            assert (
                await http.put(upload, content=file_bytes(), headers=headers)
            ).status_code == 411
            assert (await http.put(upload, content=data * 3, headers=headers)).status_code == 413
            binary = await http.put(
                upload,
                content=file_bytes(),
                headers=headers | {"Content-Length": str(len(data))},
            )
            assert binary.raise_for_status().json()["complete"]
            assert (await http.post("/v2/cad/import", json=ref, headers=other)).status_code == 404
            wrong = await http.post(
                "/v2/cad/import", json=ref | {"expected_unit": "mm"}, headers=headers
            )
            assert wrong.status_code == 422 and "CAD_UNIT_MISMATCH" in wrong.text
            not_installed = await http.post(
                "/v2/assembly", json={"source": ref["sha256"]}, headers=headers
            )
            assert not_installed.status_code == 404

            assert (await call("artifact_register", ref))["complete"]
            original = await call("cad_import", ref | {"expected_unit": "in"})
            assert original["input"]["source_units"] == ["in"]
            assert original["sha256"]["original.step"] == ref["sha256"]
            assert "source-info.json" in original["sha256"]
            assert original["matches"] == 2
            probe = next(item for item in original["items"] if item["names"][-1] == "Probe")
            assert probe["bounds"][0] == pytest.approx(30.4)
            assert probe["bounds"][3] == pytest.approx(55.8)
            source = original["source"]
            moved = await call(
                "assembly_edit",
                {
                    "source": source,
                    "operations": [
                        {"op": "move", "target": probe["id"], "pose": {"translation_mm": [4, 2, 0]}}
                    ],
                    "preview": False,
                },
            )
            exported = await call("cad_export", {"base": moved["handle"], "profile": "ap242"})
            assert exported["summary"]["step_profile"] == "ap242"
            assert exported["base"] == moved["handle"]
            report = (
                (
                    await http.post(
                        "/v2/cad/validate", json={"handle": exported["handle"]}, headers=headers
                    )
                )
                .raise_for_status()
                .json()
            )
            assert report["sha256"] == exported["sha256"]["assembly.step"]
            assert report["solids"] == report["placements"] == 2
            assert not report["new_invalid_ids"]
            assert "AP242" in report["file_schema"]
            assert report["max_translation_error_mm"] < 1e-8
            other_scope = await http.post(
                "/v2/cad/validate", json={"handle": exported["handle"]}, headers=other
            )
            assert other_scope.status_code == 404
            return exported["handle"]

    handle = asyncio.run(exercise())
    final = scoped / "v2" / handle.split(".")[0] / "assembly.step"
    shapes = cq.importers.importStep(str(final)).solids().vals()
    sizes = sorted((s.BoundingBox().xmin, s.BoundingBox().xmax) for s in shapes)
    assert sizes[0] == pytest.approx((0.0, 7.0))
    assert sizes[1] == pytest.approx((34.4, 59.8))

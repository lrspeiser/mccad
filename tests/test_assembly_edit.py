"""Reopen a non-robot assembly after a cross-source edit through the HTTP API."""

import json

import cadquery as cq
import pytest
from starlette.testclient import TestClient

from examples.assembly_edit_demo import arguments, fixture
from mccad.assembly_edit import AssemblyRevision, read_revision
from mccad.http import app
from mccad.imports import AssemblyReview, install, review
from mccad.revisions import Missing


def test_assembly_edit_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("MCCAD_TOKEN", "fixture-token")
    fixture(tmp_path)
    source = install(tmp_path / "fixture.step")
    wider = install(tmp_path / "wide-adapter.brep")
    stop = install(tmp_path / "stop.step")
    original = review(AssemblyReview(source=source, limit=100))
    operations = arguments(original["items"], wider, stop)
    request = {"source": source, "operations": operations}
    before = {row["id"]: row for row in original["items"]}

    with TestClient(app, headers={"Authorization": "Bearer fixture-token"}) as client:
        preview = client.post("/v2/assembly/edit", json=request)
        assert preview.status_code == 200, preview.text
        assert preview.json()["status"] == "preview"
        assert "handle" not in preview.json()
        assert preview.json()["summary"]["occurrences"] == 10
        deny = request | {"require_retained": [operations[0]["target"]]}
        assert client.post("/v2/assembly/edit", json=deny).status_code == 404
        stale = request | {"source": wider}
        assert client.post("/v2/assembly/edit", json=stale).status_code == 404
        response = client.post("/v2/assembly/edit", json=request | {"preview": False})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "review_only"
        assert result["summary"]["invalid_ids"] == []
        assert result["summary"]["fit"]["unresolved"] == []
        handle = result["handle"]
        rig = client.post(
            "/v2/assembly/revision",
            json={
                "handle": handle,
                "target": operations[1]["target"],
            },
        ).json()
        assert rig["matches"] == 3
        for row in rig["items"]:
            assert row["matrix"][0][3] == pytest.approx(before[row["id"]]["matrix"][0][3] + 22)
        rotated = client.post(
            "/v2/assembly/edit",
            json={
                "base": handle,
                "operations": [
                    {
                        "op": "move",
                        "target": operations[1]["target"],
                        "pose": {"angle_deg": 180, "pivot_mm": [-40, 0, 19]},
                    }
                ],
            },
        )
        assert rotated.status_code == 200, rotated.text
        assert {round(row["matrix"][0][3]) for row in rotated.json()["items"]} == {-40, -26}

    ledger = tmp_path / "out" / "v2" / handle.split(".")[0]
    readback = json.loads((ledger / "reopened.json").read_text())
    assert (readback["solids"], readback["new_invalid_ids"]) == (10, [])
    assert readback["max_translation_error_mm"] < 1e-6
    assert review(AssemblyReview(source=source))["sha256"] == original["sha256"]
    wrong = handle[:-1] + ("1" if handle[-1] == "0" else "0")
    with pytest.raises(Missing):
        read_revision(AssemblyRevision(handle=wrong))


def test_edit_preserves_disconnected_solids_and_surfaces(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "out"))
    part = cq.Workplane("XY").box(4, 5, 6).val()
    sheet = cq.Face.makePlane(3, 7, (0, 0, 10))
    combined = cq.Compound.makeCompound([part, sheet])
    path = tmp_path / "mixed.brep"
    combined.exportBrep(str(path))
    source = install(path)
    response = review(AssemblyReview(source=source))
    assert sorted(row["properties"]["kind"] for row in response["items"]) == ["Face", "Solid"]


def test_edit_detects_collision(tmp_path, monkeypatch):
    from mccad.assembly_edit import AssemblyEdit, edit

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "out"))
    fixture(tmp_path)
    source = install(tmp_path / "fixture.step")
    rows = review(AssemblyReview(source=source, limit=100))["items"]
    left = next(row for row in rows if row["names"][-2:] == ["Travel carriage", "Adapter"])
    result = edit(
        AssemblyEdit.model_validate(
            {
                "source": source,
                "operations": [
                    {"op": "move", "target": left["id"], "pose": {"translation_mm": [115, 0, 0]}}
                ],
            }
        )
    )
    assert any(hit["volume_mm3"] > 100 for hit in result["summary"]["fit"]["overlaps"])


def test_iges_face_survives_step_shell_wrapper(tmp_path, monkeypatch):
    from OCP.IGESControl import IGESControl_Writer

    from mccad.assembly_edit import AssemblyEdit, edit

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "out"))
    path = tmp_path / "panel.iges"
    writer = IGESControl_Writer()
    assert writer.AddShape(cq.Face.makePlane(5, 7).wrapped) and writer.Write(str(path))
    source = install(path)
    original = review(AssemblyReview(source=source))["items"][0]
    result = edit(
        AssemblyEdit.model_validate(
            {
                "source": source,
                "preview": False,
                "operations": [
                    {"op": "move", "target": original["id"], "pose": {"translation_mm": [11, 2, 0]}}
                ],
            }
        )
    )
    assert result["matches"] == 1 and result["items"][0]["matrix"][0][3] == pytest.approx(11)
    folder = tmp_path / "out" / "v2" / result["handle"].split(".")[0]
    report = json.loads((folder / "reopened.json").read_text())
    assert report["solids"] == 0
    assert report["wrapper_changes"] == [{"id": original["id"], "before": "Face", "after": "Shell"}]
    assert report["max_relative_surface_area_error"] < 1e-8

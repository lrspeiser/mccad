"""Measure exact revision-pinned geometry and review stable references."""

import math

import pytest

from examples.project_transfer import fixture, intent, width
from mccad.metrology import (
    GeometryMeasure,
    GeometryQuery,
    ReferenceResolve,
    geometry_measure,
    geometry_query,
    reference_resolve,
)
from mccad.revisions import Write, commit


def query(source, kind, occurrence=None, **options):
    return geometry_query(GeometryQuery(source=source, kind=kind, occurrence=occurrence, **options))


def test_measure_hole_and_clearance_and_follow_revision(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    model = fixture()
    model["graph"]["parts"]["plate"]["connectors"] = {"hole_axis": {"origin": [12, 18, 8]}}
    record = commit(Write(project="inspection", key="first", source=model, metadata=intent()))
    source = {"kind": "native", "project": "inspection", "revision": record["revision"]}
    body = query(source, "occurrence")
    initial_edges = query(source, "edge", "front", limit=64)
    circle = next(
        edge
        for edge in initial_edges["items"]
        if edge["geometry"] == "CIRCLE" and math.dist(edge["origin_mm"], [12, 18, 8]) < 1e-6
    )["reference"]
    plane = query(source, "face", "front", at_mm=[3, 4, 8])
    assert plane["status"] == "resolved"
    face = plane["items"][0]["reference"]
    joint = query(source, "connector", "rear")["items"][0]["reference"]
    datum = query(source, "interface")["items"][0]["reference"]
    features = query(source, "feature", "front")["items"]
    assert {"feature.outline", "feature.finished"} <= {row["reference"]["key"] for row in features}
    assert query(source, "face", "front", at_mm=[0, 0, 8])["status"] == "ambiguous"
    assert query(source, "vertex", "front", at_mm=[100, 0, 0])["status"] == "missing"

    front, rear = [row["reference"] for row in body["items"]]
    measure = GeometryMeasure(
        source=source,
        publish=True,
        checks=[
            {"id": "gap", "metric": "distance", "first": front, "second": rear, "min_value": 30},
            {"id": "hole", "metric": "radius", "first": circle},
            {"id": "parallel", "metric": "angle", "first": circle, "second": face},
            {"id": "pitch", "metric": "axis_offset", "first": circle, "second": joint},
            {
                "id": "location",
                "metric": "distance",
                "first": datum,
                "second": {"point_mm": [12, 18, 0]},
            },
            {"id": "box", "metric": "bounds", "first": front},
        ],
    )
    report = geometry_measure(measure)
    results = {row["id"]: row for row in report["measurements"]}
    assert results["gap"]["value"] == pytest.approx(27)
    assert results["gap"]["passed"] is False
    assert math.dist(*results["gap"]["witness_mm"]) == pytest.approx(27)
    assert results["hole"]["diameter_mm"] == pytest.approx(6)
    assert results["parallel"]["value"] == pytest.approx(0)
    assert results["pitch"]["value"] == pytest.approx(75)
    assert results["location"]["value"] == pytest.approx(8)
    assert results["box"]["size_mm"] == pytest.approx([48, 36, 8])
    assert report["bundle"]["geometry_review"]["failed"] == 1
    assert (tmp_path / "v2" / report["bundle"]["run"] / "geometry-review.json").is_file()

    changed = commit(
        Write(project="inspection", key="resize", base=record["revision"], operations=[width(60)])
    )
    target = source | {"revision": changed["revision"]}
    stale = GeometryMeasure(
        source=target,
        checks=[
            {"id": "hole", "metric": "radius", "first": circle},
        ],
    )
    with pytest.raises(ValueError, match="different CAD revision"):
        geometry_measure(stale)
    match = reference_resolve(ReferenceResolve(source=source, target=target, reference=circle))
    assert match["status"] == "resolved"
    assert match["match"]["reference"]["key"] == circle["key"]
    assert match["match"]["reference"]["source_id"] != circle["source_id"]
    remap = reference_resolve(ReferenceResolve(source=source, target=target, reference=face))
    assert remap["status"] == "ambiguous"
    assert len(remap["candidates"]) > 1 and "match" not in remap


def test_checked_step_pose_reuses_local_face_identity(tmp_path, monkeypatch):
    import cadquery as cq

    from mccad.assembly_edit import AssemblyEdit, ExportCAD, edit, export_cad
    from mccad.cad_ingest import ImportCAD, RegisterCAD, import_cad, register
    from tests.test_cad_ingest import chunk, reference

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "result"))
    step = tmp_path / "rail.step"
    model = cq.Assembly(name="Fixture")
    model.add(cq.Solid.makeBox(12, 6, 4), name="rail")
    model.export(str(step))
    data = step.read_bytes()
    registration = reference(data, "step")
    register(RegisterCAD(**chunk(registration, data)))
    installed = import_cad(ImportCAD(**registration))
    occurrence = installed["items"][0]["id"]
    emitted = export_cad(ExportCAD(source=installed["source"]))
    before = {"kind": "exchange", "handle": emitted["handle"]}
    probe = query(before, "face", occurrence, at_mm=[4, 3, 4])["match"]
    moved = edit(
        AssemblyEdit.model_validate(
            {
                "base": emitted["handle"],
                "preview": False,
                "operations": [
                    {
                        "op": "move",
                        "target": occurrence,
                        "pose": {
                            "axis": [0, 1, 0],
                            "angle_deg": 90,
                            "pivot_mm": [0, 0, 0],
                            "translation_mm": [15, 0, 3],
                        },
                    }
                ],
            }
        )
    )
    after = {"kind": "exchange", "handle": moved["handle"]}
    result = reference_resolve(
        ReferenceResolve(source=before, target=after, reference=probe["reference"])
    )
    assert result["status"] == "resolved"
    mapped = result["match"]
    assert mapped["reference"]["key"] == probe["reference"]["key"]
    assert mapped["direction"] == pytest.approx([1, 0, 0])
    assert mapped["center_mm"] != pytest.approx(probe["center_mm"])
    report = geometry_measure(
        GeometryMeasure(
            source=after,
            checks=[
                {
                    "id": "bounds",
                    "metric": "bounds",
                    "first": mapped["reference"],
                }
            ],
        )
    )
    assert report["measurements"][0]["size_mm"] == pytest.approx([0, 6, 12], abs=1e-6)

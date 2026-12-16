"""Picture and robot regressions, including rejected candidates and imported STEP."""

import base64
from pathlib import Path

import cadquery as cq
import pytest
from starlette.testclient import TestClient

from examples.picture_parts import plate
from mccad.assembly_edit import ExportCAD, export_cad
from mccad.change import Accept, accept
from mccad.design_workflow import AttachmentUpload, workflow_attach
from mccad.http import app
from mccad.imports import install
from mccad.picture import Drawing, ImageDesign, ImagePreview, image_to_cad, image_trace
from mccad.revisions import Conflict, Write, commit
from mccad.robot_compare import RobotComparison, robot_compare
from mccad.robot_inputs import RobotHistory, robot_inputs


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.setenv("MCCAD_TOKEN", "local-test")


@pytest.mark.fea
def test_image_gate():
    pytest.importorskip("shapely")
    req = {"project": "test-plate", "drawing": Drawing(**plate()), "width_mm": 100}
    with TestClient(app, headers={"Authorization": "Bearer local-test"}) as client:
        resp = client.post("/v2/picture/trace", json=ImageDesign(**req).model_dump())
        assert resp.status_code == 200
        graph = resp.json()["source"]
        graph["graph"]["features"]["opening_1"]["origin"][0] += 12
        res = client.post(
            "/v2/picture/preview",
            json=ImagePreview(**req, key="wrong", mode="proposal", proposal=graph).model_dump(),
        )
        assert res.status_code == 200, res.text[:240]
        preview = res.json()
        assert not preview["can_commit"]
        assert (
            preview["image_check"]["iou"] > 0.95
            and not preview["image_check"]["checks"]["openings"]
        )
        with pytest.raises(Conflict, match="BRIEF_CHECKS"):
            accept(
                Accept(
                    project=req["project"], preview=preview["handle"], revision=preview["revision"]
                )
            )
    estimate = image_to_cad(ImagePreview(**req, key="provisional"))
    assert not estimate["can_commit"] and estimate["image_check"]["status"] == "unverified"
    good = image_to_cad(ImagePreview(**req, key="calibrated", thickness_mm=8))
    assert good["can_commit"] and good["image_check"]["expected_openings"] == 3


@pytest.mark.fea
def test_picture_scope_and_bad_loop():
    pytest.importorskip("shapely")
    data = (Path(__file__).parents[1] / "examples/pictures/wrench.jpg").read_bytes()
    state = workflow_attach(
        AttachmentUpload(
            project="first", filename="tool.jpg", content=base64.b64encode(data).decode()
        )
    )
    key = state["attachments"][0]["id"]
    with pytest.raises(ValueError, match="this project's brief"):
        image_trace(ImageDesign(project="second", attachment=key))
    source = image_trace(
        ImageDesign(
            project="first",
            attachment=key,
            keep_holes=False,
            threshold=8,
            width_mm=200,
            thickness_mm=6,
        )
    )
    assert source["trace"]["dimensions_supplied"]
    bad = plate()
    bad["loops"][1] = [[1, 1], [7, 1], [7, 10]]
    with pytest.raises(ValueError, match="inside"):
        image_trace(ImageDesign(project="first", drawing=Drawing(**bad)))


def native(project, width, height):
    graph = {"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}}
    for name, w, z, h in [("frame", width, 0, 20), ("load", 100, 20, height)]:
        graph["features"][name] = {
            "op": "rectangle_extrude",
            "origin": [-w / 2, -80, z],
            "size": [w, 160],
            "height": h,
        }
        graph["parts"][name] = {"body": name, "density_kg_m3": 1800}
        graph["occurrences"][name] = {"part": name, "origin": [0, 0, 0]}
    saved = commit(
        Write(project=project, key="first", source={"kind": "custom.v1", "graph": graph})
    )
    return {
        "id": project,
        "source": {"kind": "native", "project": project, "revision": saved["revision"]},
        "center_mm": [0, 0, 0],
        "track_mm": 165,
        "wheelbase_mm": 145,
        "module": {
            "members": ["load"],
            "mount": "frame",
            "seats": ["load"],
            "datum_mm": [0, 0, 20],
            "target": "load",
            "interface": "A",
        },
    }


@pytest.mark.motion
def test_robot_gates_and_http():
    pytest.importorskip("mujoco")
    a, b = native("small", 200, 20), native("large", 300, 40)
    assert robot_inputs(RobotHistory(project="small"))["history"][0]["names"] == ["frame", "load"]
    data = {
        "project": "small",
        "robots": [a, b],
        "mission": {"max_width_mm": 220, "min_target_top_mm": 50},
    }
    with TestClient(app, headers={"Authorization": "Bearer local-test"}) as client:
        res = client.post("/v2/robots/compare", json=data)
        assert res.status_code == 200, res.text[:320]
        report = res.json()["comparison"]
    assert report["ranking"] == ["candidate-3"] and report["drive_trials"] == 300
    win = report["cases"][2]
    assert win["sprint"]["consistent"] and win["turn"]["consistent"]
    assert win["collision_count"] == 0 and win["seat_gap_mm"] < 1e-5
    assert win["mass_kg"] == pytest.approx(2.304)
    assert win["ngspice"]["status"] in ("unavailable", "passed")
    b["module"]["datum_mm"][-1] += 5
    data["mission"]["max_width_mm"] = 100
    fail = robot_compare(RobotComparison.model_validate(data))["comparison"]
    assert fail["recommendation"] is None
    assert "interference" in fail["cases"][2]["failures"]
    assert "unseated module" in fail["cases"][3]["failures"]
    b["module"]["members"] = ["load", "absent"]
    with pytest.raises(ValueError, match="Unknown occurrences"):
        robot_compare(RobotComparison.model_validate(data))


@pytest.mark.motion
def test_imported_drive_trial(tmp_path):
    pytest.importorskip("mujoco")
    path = tmp_path / "box.step"
    cq.Workplane("XY").box(220, 200, 35).translate((0, 0, 17.5)).val().exportStep(str(path))
    exported = export_cad(ExportCAD(source=install(path)))
    a = {
        "id": "existing",
        "source": {"kind": "exchange", "handle": exported["handle"]},
        "center_mm": [0, 0, 0],
        "track_mm": 150,
        "wheelbase_mm": 145,
    }
    req = {
        "project": "compared",
        "robots": [a, a | {"id": "modified", "drive": {"extra_mass_per_corner_kg": 1}}],
    }
    with pytest.raises(ValueError, match="density"):
        robot_compare(RobotComparison.model_validate(req))
    for row in req["robots"]:
        row["density_kg_m3"] = 2700
    study = robot_compare(RobotComparison.model_validate(req))["comparison"]
    first, second = study["cases"]
    assert second["mass_kg"] - first["mass_kg"] == pytest.approx(4)
    assert first["sprint"]["scipy_s"] < second["sprint"]["scipy_s"]


@pytest.mark.fea
def test_paired_projection_and_local_error(tmp_path):
    pytest.importorskip("shapely")
    from examples.picture_parts import bracket
    from mccad.packages import save
    from mccad.picture import extract, prepare_image
    from mccad.picture_check import compare

    raw = bracket()
    command, (report, masks) = prepare_image(ImagePreview(**raw, key="two"))
    features = command.source.graph["features"]
    assert features["plan"]["op"] == "sketch_extrude"
    assert features["elevation"]["op"] == "extrude_xz"
    assert features["front_hole_1"]["op"] == "cylinder_y"
    bad = command.source.model_copy(deep=True)
    bad.graph["features"]["front_hole_1"]["origin"][2] -= 9
    mismatch = image_to_cad(
        ImagePreview(**(raw | {"mode": "proposal", "key": "low", "proposal": bad}))
    )
    assert not mismatch["can_commit"]
    assert mismatch["image_check"]["checks"]["openings"]
    assert not mismatch["image_check"]["checks"]["front_openings"]
    valid = image_to_cad(ImagePreview(**raw, key="new"))
    assert valid["can_commit"] and valid["image_check"]["front"]["matched_openings"] == 1
    assert valid["image_check"]["matched_openings"] == 2
    # An incorrect rectangle can match nearly all pixels but lose tiny chamfers.
    flat = raw | {"mode": "flat", "front": None, "thickness_mm": 10}
    _, report, masks = extract(ImageDesign(**flat))
    save(tmp_path, "image-trace.json", report)
    masks[0].save(tmp_path / "image-mask.png")
    model = cq.Solid.makeBox(120, 65, 10)
    for x, y in ((92.375, 15.375), (92.375, 49.375)):
        model = model.cut(cq.Solid.makeCylinder(5.125, 12, (x, y, -1)))
    model.exportStep(str(tmp_path / "assembly.step"))
    check = compare(tmp_path)
    assert check["iou"] > 0.98 and check["checks"]["openings"]
    assert not check["checks"]["local_outline"] and check["status"] == "failed"


@pytest.mark.motion
def test_contact_chain_includes_each_donor():
    pytest.importorskip("mujoco")
    from mccad.robot_worker import unattached

    placed = {
        k: cq.Solid.makeBox(3, 3, 2, (0, 0, z))
        for k, z in {"base": 0, "foot": 2, "post": 4, "load": 7}.items()
    }
    assert unattached("base", ["load", "foot", "post"], placed) == ["load"]
    placed["load"] = placed["load"].translate((0, 0, -1))
    assert not unattached("base", ["load", "foot", "post"], placed)


def test_one_signed_comparison_appears_on_both_parents(tmp_path):
    from mccad.api import outputs
    from mccad.packages import publish_files
    from mccad.review_history import ReviewHistory, review_history
    from mccad.revisions import Read, read

    first = native("linked", 200, 20)["source"]["revision"]
    source = read(Read(project="linked"))["source"]
    source["graph"]["features"]["load"]["height"] = 40
    second = commit(Write(project="linked", key="two", source=source, base=first))["revision"]
    handles = []
    for n in range(2):
        folder = outputs() / "v2" / f"tmp{n}"
        folder.mkdir()
        item = publish_files(
            folder,
            {
                "project": "linked",
                "branch": "main",
                "status": "robot_comparison",
                "revisions": [first, second, first],
                "comparison": {"recommendation": None},
            },
        )
        handles.append(item["handle"])
    for revision in [first, second]:
        req = ReviewHistory(project="linked", revision=revision, limit=1)
        page = review_history(req)
        assert page["reviews"][0]["handle"] == handles[1]
        more = review_history(req.model_copy(update={"before": page["next_before"]}))
        assert [row["handle"] for row in more["reviews"]] == handles[:1]
        assert more["next_before"] is None

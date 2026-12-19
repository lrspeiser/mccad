"""Offline checks for single-step Bambu handoff. No physical printer required."""

import hashlib
import json
import struct
import zipfile

import numpy as np
import pytest

from mccad import guide_plate as plate
from mccad import print_bed as bed


def mesh():
    # Tetrahedron with a single horizontal face on top and a point below.
    a, b, c, d = (1, 2, 10), (9, 2, 10), (1, 8, 10), (3, 4, 8)
    faces = [(a, b, c), (b, a, d), (c, b, d), (a, c, d)]
    return (
        bytes(80)
        + struct.pack("<I", len(faces))
        + b"".join(struct.pack("<12fH", 0, 0, 1, *p, *q, *r, 0) for p, q, r in faces)
    )


def test_largest_face_down_without_mirroring():
    raw = mesh()
    turned, metrics = plate.orient(raw)
    assert metrics == {"bed_face": "+Z", "size_mm": [8, 6, 2], "contact_mm2": 24}
    assert struct.unpack_from("<12f", turned, 84) == (0, 0, -1, 0, 6, 0, 8, 6, 0, 0, 0, 0)

    def volume(data):
        a, b, c = np.array(struct.unpack_from("<9f", data, 96)).reshape(3, 3)
        d = np.array(struct.unpack_from("<3f", data, 170))
        return np.linalg.det([b - a, c - a, d - a])

    assert volume(turned) == pytest.approx(volume(raw))
    assert plate.orient(turned)[0] == turned


@pytest.mark.parametrize(
    "raw", [b"", mesh()[:-1], mesh()[:96] + struct.pack("<f", float("nan")) + mesh()[100:]]
)
def test_bad_mesh(raw):
    with pytest.raises(ValueError):
        plate.orient(raw)


@pytest.fixture
def step():
    request = plate.PrintStep(project="desk", run="a" * 32, step=2, guide_id="b" * 64)
    row = {"print_step": True, "items": ["part:cap", "part:bolt"], "occurrences": ["right", "bolt"]}
    data = {
        "guide_id": request.guide_id,
        "guide": {
            "steps": [{}, row],
            "instructions": [
                {"route": "make", "items": ["part:cap"]},
                {"route": "buy", "items": ["part:bolt"]},
            ],
        },
        "printer_profile": {"printer": "test"},
        "items": [
            {"id": "part:cap", "occurrences": ["left", "right"]},
            {"id": "part:bolt", "occurrences": ["bolt"]},
        ],
    }
    return request, data, row


def test_only_selected_copy_without_bought_hardware(step):
    req, data, row = step
    assert plate.selection(req, data).occurrences == ["right"]
    for bad in (None, ["other"], ["bolt"], ["left", "left"]):
        row["occurrences"] = bad
        with pytest.raises(ValueError):
            plate.selection(req, data)


def test_obsolete_guide_non_print_step_and_missing_printer(step):
    req, data, _ = step
    for n in (1, 3):
        with pytest.raises(ValueError, match="print step"):
            plate.selection(req.model_copy(update={"step": n}), data)
    with pytest.raises(ValueError, match="changed"):
        plate.selection(req, data | {"guide_id": "d" * 64})
    with pytest.raises(ValueError, match="presets"):
        plate.selection(req, data | {"printer_profile": None})


def test_build_surface_from_studio_preferences(tmp_path, monkeypatch):
    config = tmp_path / "BambuStudio.conf"
    (tmp_path / "MacOS").mkdir()
    (tmp_path / "MacOS" / "BambuStudio").touch()
    monkeypatch.setattr(bed, "APP", tmp_path)
    monkeypatch.setattr(bed, "CONFIG", config)
    monkeypatch.setattr(bed, "vendor_profile", lambda k, n: {"name": n})
    prefs = {
        "presets": {"machine": "m", "process": "p", "filaments": ["f"]},
        "app": {"curr_bed_type": "4"},
    }
    config.write_text(json.dumps(prefs))
    assert bed.settings()["process"]["curr_bed_type"] == "Textured PEI Plate"
    prefs["app"]["curr_bed_type"] = "99"
    config.write_text(json.dumps(prefs))
    with pytest.raises(ValueError, match="build plate"):
        bed.settings()


def test_check_settings_and_guide_before_publishing(step, tmp_path, monkeypatch):
    req, data, _ = step
    profile = {
        "printer": "P",
        "process": "Standard",
        "filament": "PLA",
        "nozzle_mm": 0.2,
        "layer_mm": 0.1,
        "walls": 4,
        "infill": "15%",
        "supports": False,
    }
    data["printer_profile"] = profile
    presets = {"machine": {}, "process": {"curr_bed_type": "Textured PEI Plate"}}
    monkeypatch.setattr(plate, "snapshot", lambda r: data)
    monkeypatch.setattr(plate, "stored_result", lambda r: (tmp_path, {}))
    monkeypatch.setattr(plate, "outputs", lambda: tmp_path)
    monkeypatch.setattr(bed, "settings", lambda: presets)
    monkeypatch.setattr(bed, "saved_profile", lambda p: profile)
    monkeypatch.setattr(bed, "inputs", lambda root, manifest, keys: {k: mesh() for k in keys})

    def fake(folder, profiles, objects, *, filenames, auto_orient):
        assert not auto_orient and filenames == ["01-right.stl"]
        with zipfile.ZipFile(folder / "plate.3mf", "w") as z:
            z.writestr(
                "3D/3dmodel.model",
                "<model><resources><object/></resources><build><item/></build></model>",
            )
            z.writestr("3D/Objects/object_1.model", "mesh")
            z.writestr(
                "Metadata/model_settings.config",
                '<config><object/><plate><metadata key="gcode_file" value="Metadata/plate_1.gcode"/><model_instance/></plate></config>',
            )
            z.writestr(
                "Metadata/slice_info.config",
                '<config><plate><warning msg="Review plate" /></plate></config>',
            )
            z.writestr("Metadata/plate_1.gcode", b"toolpath")
            z.writestr(
                "Metadata/project_settings.config",
                json.dumps({"nozzle_diameter": ["0.2"], "enable_support": "0"}),
            )

    monkeypatch.setattr(bed, "run_cli", fake)
    result = profile | {
        "parts": ["right"],
        "grams": 2,
        "layers": 20,
        "total_time": "1m",
        "seconds": 60,
        "gcode_sha256": hashlib.sha256(b"toolpath").hexdigest(),
        "bed": "Cool Plate",
    }
    monkeypatch.setattr(bed, "report", lambda *args, **kw: result)
    with pytest.raises(ValueError, match="Slicer settings"):
        plate.prepare_print_step(req)
    result["bed"] = "Textured PEI Plate"
    reads = iter([data, data | {"guide_id": "c" * 64}])
    monkeypatch.setattr(plate, "snapshot", lambda r: next(reads))
    with pytest.raises(ValueError, match="changed"):
        plate.prepare_print_step(req)
    assert not list(tmp_path.rglob("*.3mf"))
    monkeypatch.setattr(plate, "snapshot", lambda r: data)
    ready = plate.prepare_print_step(req)
    f = tmp_path / "desktop" / "print-plates" / ready["filename"]
    assert plate.sha(f) == ready["sha256"] and ready["parts"] == ["right"]
    assert f.name.endswith(".gcode.3mf") and ready["warnings"] == ["Review plate"]
    with zipfile.ZipFile(f) as preview:
        assert preview.read("Metadata/plate_1.gcode") == b"toolpath"
        assert "3D/Objects/object_1.model" not in preview.namelist()
        assert b"<item" not in preview.read("3D/3dmodel.model")
        assert b"model_instance" not in preview.read("Metadata/model_settings.config")
    with zipfile.ZipFile(f.with_name(ready["editable_filename"])) as source:
        assert source.read("3D/Objects/object_1.model") == b"mesh"

    data["revision"] = "a" * 64
    result["paths"] = {}
    choice = plate.MakePlate(
        project=req.project,
        branch=req.branch,
        run=req.run,
        profile=profile,
        revision=data["revision"],
        occurrences=["right"],
    )
    receipt = plate.prepare_make_plate(choice)
    folder = tmp_path / "desktop" / "manufacturing" / receipt["folder"]
    (entry,) = receipt["files"]
    (file,) = folder.iterdir()
    assert file.name == entry["filename"] and file.suffix == ".3mf"
    assert receipt["plate"]["parts"] == ["right"] and plate.sha(file) == entry["sha256"]
    with zipfile.ZipFile(file) as editable:
        assert editable.read("3D/Objects/object_1.model") == b"mesh"


def test_shared_plate_pins_cad_settings_and_each_copy(step):
    req, data, _ = step
    data["revision"] = "a" * 64
    target = plate.MakePlate(
        project=req.project,
        branch=req.branch,
        run=req.run,
        profile=data["printer_profile"],
        revision=data["revision"],
        occurrences=["left", "right"],
    )
    assert plate.plate_selection(target, data).occurrences == ["left", "right"]
    for update in [
        {"occurrences": ["right", "right"]},
        {"occurrences": ["other"]},
        {"revision": "c" * 64},
        {"profile": {"printer": "other"}},
    ]:
        with pytest.raises(ValueError):
            plate.plate_selection(target.model_copy(update=update), data)

"""Synthetic Bambu exports for offline checks. Never invoke the printer or slicer here."""

import hashlib
import io
import json
import zipfile

import pytest

from mccad import print_bed as bed
from mccad.viewer import ViewerProduction

OBJECTS = {"left": b"mesh1", "right": b"mesh1", "wheel": b"mesh2"}
GCODE = """; HEADER_BLOCK_START
; model printing time: 4h 10m 45s; total estimated time: 4h 17m 6s
; total layer number: 244
; HEADER_BLOCK_END
; CHANGE_LAYER
; start printing object, unique label id: 1
G1 X11 Y10
; FEATURE: Outer wall
G3 X10 Y11 I-1 J0 E0.2
G1 X11 Y10 E0.3
; stop printing object
; CHANGE_LAYER
; start printing object, unique label id: 1
G1 X42 Y42
; FEATURE: Outer wall
G1 X43 Y43 E0.4
"""
PLATE = """<plate>
<metadata key="outside" value="false"/><metadata key="index" value="1"/>
<metadata key="prediction" value="15426"/><metadata key="weight" value="30.09"/>
<object identify_id="1" name="item_01.stl" skipped="false"/>
<object identify_id="2" name="item_02.stl" skipped="false"/>
<object identify_id="3" name="item_03.stl" skipped="false"/>
<filament used_m="9.93"/>
</plate>"""


def read(plate=PLATE, code=GCODE, offset="0x0"):
    settings = {
        "printer_settings_id": "Printer",
        "extruder_offset": [offset],
        "print_settings_id": "Standard",
        "filament_settings_id": ["PLA"],
        "curr_bed_type": "Plate",
        "layer_height": "0.1",
        "sparse_infill_density": "15%",
        "wall_loops": "4",
        "filament_cost": ["24.99"],
    }
    with zipfile.ZipFile(io.BytesIO(), "w") as z:
        z.writestr("Metadata/slice_info.config", "<config>" + plate + "</config>")
        z.writestr("Metadata/project_settings.config", json.dumps(settings))
        z.writestr("Metadata/plate_1.gcode", code)
        return bed.report(z, OBJECTS, bed.BedOptions(occurrences=list(OBJECTS)))


def test_complete_plate():
    result = read()
    assert result["parts"] == list(OBJECTS) and result["plates"] == 1
    assert result["grams"] == 30.09 and result["seconds"] == 15426
    assert result["cost"]["home_minor"] == 75
    assert result["cost"]["commercial_minor"] == 75 + 800 + 675
    assert result["gcode_sha256"] == hashlib.sha256(GCODE.encode()).hexdigest()
    assert result["layers"] == 244 and result["total_time"] == "4h 17m 6s"
    assert result["paths"]["wheel"] == []
    (trace,) = result["paths"]["left"]
    assert trace[0] == trace[-1] == [11, 10]
    assert trace[-2] == [10, 11] and len(trace) > 3


@pytest.mark.parametrize(
    "plate,reason",
    [
        (PLATE * 2, "multiple plates"),
        (PLATE.replace('value="false"', 'value="true"'), "beyond"),
        (PLATE.replace('skipped="false"', 'skipped="true"', 1), "omitted"),
        (PLATE.replace("item_03", "item_01"), "omitted"),
        (PLATE.replace("30.09", "nan"), "weight"),
    ],
)
def test_reject_incomplete_slices(plate, reason):
    with pytest.raises(ValueError, match=reason):
        read(plate)


def test_no_header():
    with pytest.raises(ValueError, match="header"):
        read(code="broken")


def test_plate_overrides():
    rates = bed.BedOptions(
        occurrences=["wheel"],
        filament_per_kg_minor=1000,
        machine_hourly_minor=500,
        setup_minor=0,
        operator_minutes=6,
        operator_hourly_minor=2000,
    )
    values = bed.costs(rates, 12.5, "24.99", 1800)
    assert values["home_minor"] == 13
    assert values["commercial_minor"] == 13 + 200 + 250
    with pytest.raises(ValueError):
        bed.BedOptions(occurrences=["wheel"], operator_minutes=-1)


def test_signed_mesh_only(tmp_path, monkeypatch):
    monkeypatch.setattr(
        bed,
        "result_parts",
        lambda *args: {"items": [{"id": "part:grip", "occurrences": ["left", "right"]}]},
    )
    filename = "part-grip.stl"
    (tmp_path / filename).write_bytes(b"test")
    manifest = {"sha256": {filename: hashlib.sha256(b"test").hexdigest()}}
    assert bed.inputs(tmp_path, manifest, ["left", "right"]) == {"left": b"test", "right": b"test"}
    with pytest.raises(ValueError, match="only once"):
        bed.inputs(tmp_path, manifest, ["left", "left"])
    with pytest.raises(ValueError, match="occurrences"):
        bed.inputs(tmp_path, manifest, ["other"])
    (tmp_path / filename).write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        bed.inputs(tmp_path, manifest, ["left"])


def test_presets(tmp_path, monkeypatch):
    monkeypatch.setattr(bed, "PROFILES", tmp_path)
    d = tmp_path / "machine"
    d.mkdir()
    (d / "base.json").write_text('{"foo":"base","bar":"base"}')
    (d / "active.json").write_text('{"inherits":"base","foo":"active"}')
    assert bed.vendor_profile("machine", "active") == {"foo": "active", "bar": "base"}
    (d / "base.json").write_text('{"inherits":"active"}')
    with pytest.raises(ValueError, match="cyclic"):
        bed.vendor_profile("machine", "base")
    with pytest.raises(ValueError, match="Invalid"):
        bed.vendor_profile("machine", "../secret")


def test_bed_mode_is_one_off():
    req = {"handle": "a" * 32 + "." + "b" * 64, "occurrence": "left", "quantity": 1}
    assert ViewerProduction(**req, cost_mode="home", slice_bed=True).slice_bed
    for change in (
        {"slice_bed": True},
        {"cost_mode": "home", "quantity": 100},
        {"cost_mode": "commercial", "route": "make"},
        {"cost_mode": "home", "bed_occurrences": ["left", "left"]},
    ):
        with pytest.raises(ValueError):
            ViewerProduction(**(req | change))


def test_guide_only_receives_selected_slicer_values(monkeypatch):
    presets = {
        "machine": {
            "name": "Lab printer",
            "nozzle_diameter": ["0.2"],
            "machine_start_gcode": "ignore",
        },
        "process": {
            "name": "Fine",
            "layer_height": "0.10",
            "wall_loops": "4",
            "sparse_infill_density": "15%",
            "enable_support": "0",
        },
        "filament": {"name": "PLA"},
    }
    monkeypatch.setattr(bed, "settings", lambda: presets)
    assert bed.saved_profile() == {
        "printer": "Lab printer",
        "filament": "PLA",
        "process": "Fine",
        "nozzle_mm": 0.2,
        "layer_mm": 0.1,
        "walls": 4,
        "infill": "15%",
        "supports": False,
    }
    presets["machine"]["nozzle_diameter"] = []
    assert bed.saved_profile() is None


def test_illustration_uses_the_nozzle_offset_without_changing_gcode():
    result = read(offset="0x2")
    assert result["paths"]["left"][0][0] == [11, 12]
    assert result["gcode_sha256"] == read()["gcode_sha256"]

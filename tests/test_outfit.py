"""Regress the fitted drive on the offline synthesis and publication path."""

import csv
import itertools
import json
from collections import Counter
from pathlib import Path

import ezdxf
import pytest

from mccad.swerve import Swerve
from mccad.synthesis import Synthesize, rank, synthesize


def test_outfit_rejects_excess_perimeter_small_frame_and_mass():
    def summary(**dims):
        choices, screen = rank(Swerve(kind="swerve_base.v1", outfit=True, **dims))
        assert not choices
        return screen["rejected_by"]

    assert summary()["fitted_mass_g"] == 3
    assert summary(width_in=25, max_mass_g=32000)["minimum_width_in"] == 3
    assert summary(depth_in=29, max_mass_g=32000)["perimeter_in"] == 3
    assert "outfit" not in Swerve(kind="swerve_base.v1").model_dump()


def test_fitted_design(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "outfit-test")
    req = json.loads((Path(__file__).parents[1] / "examples/outfit/drive.json").read_text())
    req["requirement"]["include_vendor_step"] = False
    result = synthesize(Synthesize.model_validate(req))
    assert result["outcome"] == "selected"
    b = result["bundle"]
    root = tmp_path / "v2" / b["run"]
    assert b["solids"] == 196 and b["interference_count"] == 0
    assert b["mass_g"] == pytest.approx(21191.5632)
    assert b["swerve"]["frame_mass_g"] < 3763.72
    budget = json.loads((root / "mass-budget.json").read_text())
    assert b["swerve"]["mass_budget"] == budget
    assert budget["modeled_kg"] * 1000 == pytest.approx(b["mass_g"])
    assert budget["estimated_assembly_kg"] == pytest.approx(32.47876)
    assert budget["within_modeled_kg"]["belly_pan"] == pytest.approx(3.001738)
    shop = b["swerve"]["shop"]
    assert shop["max_axis_error_mm"] < 1e-6
    assert shop["mount_axes"] == 40 and shop["pan_axes"] == 14
    assert shop["dxf_readback"] == len(list(root.glob("*.dxf"))) == 13
    assert shop["lathe_operations"] == 0 and shop["brace_sag_mm"] < 0.4
    assert len(shop["strap_checks"]) == 4
    for pair in shop["strap_checks"]:
        assert pair["first_volume_mm3"] == pytest.approx(1032.256)
        assert pair["final_volume_mm3"] == 0
        assert pair["final_distance_mm"] == pytest.approx(28.4)

    def layers(name):
        return Counter(e.dxf.layer for e in ezdxf.readfile(root / name).modelspace())

    pan = layers("pan.dxf")
    assert pan["DRILL_THRU"] == 42 and pan["SLOT_THRU"] == 4
    assert layers("cross-outside.dxf") == {"REFERENCE_ONLY": 1, "DRILL_THRU": 2}
    assert layers("back_y.dxf")["BORE_DEPTH_1_50"] == 2

    def rows(file):
        with (root / file).open() as f:
            return list(csv.DictReader(f))

    for r in rows("make.csv"):
        for k in ["step", "dxf", "second_face"]:
            if r[k]:
                assert r[k] in b["sha256"]
    buy = rows("buy.csv")
    counts = {r["sku"]: int(r["quantity"]) for r in buy}
    assert counts["AL36"] == 1 and counts["lock10"] == 26
    assert counts["WCP-0940"] == 8 and counts["WCP-1022"] == 2
    assert "WCP-1315" not in counts and counts["Systemcore"] == 1
    assert sum(float(r["extended_usd"] or 0) for r in buy) == pytest.approx(
        b["swerve"]["purchase"]["subtotal_usd"]
    )
    wire = rows("wiring.csv")
    assert sorted(
        int(r["channel"]) for r in wire if r["net"] == "motor" and r["protection"] == "40 A"
    ) == list(range(8))
    bus = [r for r in wire if r["net"] == "CAN0"]
    assert len(bus) == 13 and bus[0]["from"] == "SC" and bus[-1]["to"] == "PDH"
    assert all(x["to"] == y["from"] for x, y in itertools.pairwise(bus))
    assert len({r["suggested_id"] for r in rows("can.csv")}) == 13
    assert (root / "shop.pdf").read_bytes().startswith(b"%PDF")


def test_low_profile_preserves_frame_and_moves_restraints():
    from pydantic import ValidationError

    from mccad.outfit import drill_map
    from mccad.swerve import model

    with pytest.raises(ValidationError, match="outfit"):
        Swerve(kind="swerve_base.v1", low_profile=True)
    base = Swerve(kind="swerve_base.v1", module="x2i", outfit=True, max_mass_g=32000)
    assert "low_profile" not in base.model_dump()
    task = Swerve.model_validate(base.model_dump() | {"low_profile": True})
    layout = rank(task)[0][0].parameters
    old = rank(base)[0][0].parameters
    assert old["width_mm"] == layout["width_mm"] == 685.8
    graph = model(layout)
    placed = graph["occurrences"]
    battery = graph["features"][graph["parts"]["battery"]["body"]]
    assert battery["size"] == [184, 170, 80]
    for part in ("switchplate", "bridge"):
        assert placed[part]["origin"][2] - placed["battery"]["origin"][2] == pytest.approx(38.1)
    jobs = drill_map(layout)
    assert len(jobs["pan"]["slots"]) == 4
    assert sorted({slot[1] for slot in jobs["pan"]["slots"]}) == pytest.approx([244.55, 428.55])
    for name in ("brace_0", "brace_1"):
        # In the rejected revision the supports at +/-127 reached the X60 housings.
        y = placed[name]["origin"][1]
        assert y > 215 and y + 25.4 < layout["depth_mm"] - 215


def test_x2i_readback_measures_relative_to_tires_and_guards_body_identity(monkeypatch):
    from mccad import swerve_vendor

    # Stub only the box measurement. Offset the floor to catch a world-Z shortcut.
    monkeypatch.setattr(swerve_vendor, "extents", lambda bounds: bounds)
    positions = {"belly": 108, "battery": 111, "bridge": 149, "switchplate": 149}
    plan = {
        "model": {"occurrences": list(positions)},
        "placements": {key: {"origin": [0, 0, z]} for key, z in positions.items()},
    }
    boxes = [
        [0, 0, z, 20, 20, z + (80 if name == "battery" else 3)] for name, z in positions.items()
    ]
    poses = {}
    for i, corner in enumerate(["rl", "rr", "fr", "fl"]):
        x = 200 * i
        poses[corner] = {"origin": [x, 0, 0]}
        group = [None] * 97
        group[94] = [x - 20, -20, 10, x + 20, 20, 111.6]
        for body in (33, 39):
            z = 62 if corner == "fr" and body == 39 else 63
            group[body] = [0, 0, z, 60.1184, 60.1184, z + 111.9801]
        boxes.extend(group)
    report = {"vendor_solids_per_module": 97, "poses": poses}
    ground = swerve_vendor.x2i_clearance(boxes, plan, report)
    assert len(ground["motor_clearances_mm"]) == 8
    assert ground["motor_clearances_mm"]["fr-x2-39"] == ground["motor_floor_mm"] == 52
    assert ground["motor_below_pan_mm"] == 46
    assert ground["battery_height_mm"] == 80
    assert ground["radio_post_mm"] == ground["breaker_post_mm"] == 38
    wheel = boxes[len(positions) + 94]
    wheel[2] += 2
    wheel[5] += 2
    with pytest.raises(ValueError, match="tread planes"):
        swerve_vendor.x2i_clearance(boxes, plan, report)
    boxes[len(positions) + 33] = wheel
    with pytest.raises(ValueError, match="X60 housing"):
        swerve_vendor.x2i_clearance(boxes, plan, report)


@pytest.mark.parametrize("offset", [-20, 20])
def test_move_battery_and_retention(offset):
    from mccad.outfit import drill_map, equipment
    from mccad.revisions import prepare

    task = Swerve(
        kind="swerve_base.v1",
        outfit=True,
        module="x2i",
        max_mass_g=32000,
        low_profile=True,
        battery_offset_y_mm=offset,
    )
    trial = rank(task)[0][0]
    source, plan = prepare(task.source(trial))
    assert source.swerve.battery_offset_y_mm == offset
    layout = equipment(trial.parameters)
    assert layout.brace_bolt_x == 132.1
    pos = plan["placements"]
    assert pos["battery"]["origin"][1] == pytest.approx(685.8 / 2 + offset)
    for i, sign in enumerate((-1, 1)):
        assert pos[f"hold_{i}"]["origin"][1] == pos["battery"]["origin"][1]
        assert pos[f"stop_e0_{i}_bolt"]["origin"][1] == pytest.approx(
            685.8 / 2 + offset + sign * 25.4
        )
    assert drill_map(trial.parameters)

import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from pydantic import ValidationError

from mccad.electrical import AssemblyWiring, receipt, wire_assembly
from mccad.wire_diagram import schedule, svg
from mccad.wire_motion import deform, neighbors, transform
from mccad.wire_spec import Travel


def request():
    return {
        "action": "schematic",
        "source": "b" * 64,
        "pins": [
            {"name": i, "occurrence": "1.2:0", "point_mm": [j, 0, 0], "evidence": "Example"}
            for j, i in enumerate("ABC")
        ],
        "nets": [{"name": "n", "pins": ["A", "B"], "od_mm": 1, "evidence": "Example"}],
    }


@pytest.mark.parametrize(
    "change",
    ["same", "missing", "reused", "conflict", "unknown_action", "zero_axis", "example", "partial"],
)
def test_bad_schedules(change):
    req = request()
    pair = req["nets"][0]
    if change == "same":
        pair["pins"] = ["A", "A"]
    if change == "missing":
        pair["pins"] = ["C", "Q"]
    if change == "reused":
        req["nets"].append({**pair, "name": "other", "pins": ["A", "C"]})
    if change == "conflict":
        req["pins"][0]["name"] = "B"
    if change == "unknown_action":
        req["action"] = "build"
    if change == "zero_axis":
        req["pins"][0]["exit_axis"] = [0, 0, 0]
    if change == "example":
        req["example"] = "hinged-lamp"
    if change == "partial":
        del req["pins"]
    with pytest.raises(ValidationError):
        AssemblyWiring(**req)


def test_step_pin_identity():
    from mccad.wire_layout import resolve_step_pins

    pins = AssemblyWiring(**request()).pins
    pins[1] = pins[1].model_copy(update={"occurrence": "1.2"})
    pins[2] = pins[2].model_copy(update={"occurrence": "1"})
    rows = [{"id": "1.2:0"}, {"id": "1.20:0"}]
    assert [p.occurrence for p in resolve_step_pins(pins, rows)] == ["1.2:0", "1.2:0", "1"]
    rows.append({"id": "1.2:1"})
    assert resolve_step_pins(pins[:1], rows) == pins[:1]
    with pytest.raises(ValueError, match="Pin B .* needs a specific body ID"):
        resolve_step_pins(pins, rows)


def test_moving_pin_and_touch():
    line = np.array([[2.0, 0, 0], [4.0, 0, 0], [6.0, 0, 0]])
    move = Travel(
        name="test",
        moving=["1"],
        axis=[0, 0, 1],
        pivot_mm=[2, 0, 0],
        lower=0,
        upper=90,
        basis="Example",
    )
    points = deform(line, *transform(move, 90), False, True)
    np.testing.assert_allclose(points[[0, -1]], [[2, 0, 0], [2, 4, 0]], atol=1e-8)
    moved = deform(line, *transform(move.model_copy(update={"kind": "slide"}), 7), True, True)
    np.testing.assert_allclose(moved, line + [0, 0, 7])
    wires = {k: {"od_mm": 1, "start_pin": k + "1", "end_pin": k + "2"} for k in ("a", "b")}
    assert neighbors({"a": line, "b": points}, wires) == {"a": "b", "b": "a"}
    assert neighbors({"a": line, "b": moved}, wires) == {}


def test_lamp_and_allowance(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "store"))
    result = wire_assembly(AssemblyWiring(example="hinged-lamp", action="harness"))
    assert result["schematic"]["declared"] == 2
    assert len(result["additions"]) == 2 and result["occurrences"] == 15
    assert result["release_ready"] is False and result["verified_connections"] == 0
    assert not result["fit"]["overlaps"]
    assert {"wire-schedule.csv", "wire-schematic.svg", "assembly.step"} <= set(result["sha256"])
    receipt_data = receipt("placement_wiring", result)
    assert len(receipt_data["schematic"]) == 2 and len(json.dumps(receipt_data)) < 256000
    assert receipt_data["wiringRun"] == result["handle"].split(".")[0]
    assert "J2P" in schedule(result) and ET.fromstring(svg(result)).tag.endswith("svg")
    poses = result["motion"][0]["poses"]
    assert len(poses) == 10 and not poses[0]["short_mm"]
    assert poses[-1]["short_mm"] == {"wire_001": 106.34, "wire_002": 106.34}
    settings = result["settings"]
    for net in settings["nets"]:
        net["extra_mm"] = 115
    settings.update(action="schematic", source=result["source"])
    # The placement viewer supplies component paths without the body suffix.
    explicit = [p["occurrence"] for p in settings["pins"]]
    for pin in settings["pins"]:
        pin["occurrence"] = pin["occurrence"].split(":")[0]
    second = wire_assembly(AssemblyWiring(**settings))
    assert [p["occurrence"] for p in second["settings"]["pins"]] == explicit
    assert all(not p["short_mm"] for p in second["motion"][0]["poses"])
    assert all(r["length_mm"] == 39.0 for r in second["routes"])
    assert not second["release_ready"]

    settings["supports"] = False
    for p in settings["pins"]:
        p["point_mm"][1] = 75
        p["point_mm"][2] = 15 if p["name"].startswith("J1") else 60
        p["exit_axis"] = [0, -1, 0]
    loop = wire_assembly(AssemblyWiring(**settings))
    assert all(
        w["length_mm"] == 160 and w["loop_mm"] == 115 and w["extra_mm"] == 0 for w in loop["routes"]
    )
    assert not loop["fit"]["overlaps"]
    assert all(not p["short_mm"] and not p["contacts"] for p in loop["motion"][0]["poses"])
    assert loop["motion"][0]["poses"][0]["preview_mm"]["wire_001"][0] == [-15, 75, 15]
    assert not loop["release_ready"]


def test_inferred_bus_partition():
    from types import SimpleNamespace

    from mccad.wire_layout import networks

    # Alternate membership to ensure a nearest-neighbor pass cannot bridge networks.
    panel = {"bounds": [0, 0, 0, 80, 20, 10], "members": []}
    motors = [
        {"id": str(i), "network": str(i % 2), "point": [120 + i * 10, 12, 10]} for i in range(6)
    ]
    links = list(
        networks(
            panel,
            motors,
            SimpleNamespace(motor=lambda d: d["point"]),
            SimpleNamespace(include_can=True),
        )
    )
    assert len(links) == 10
    assert all(
        left["network"] == right["network"] for kind, left, right, _, _ in links if kind == "CAN"
    )


def test_rank_checks_already_routed_wires():
    from types import SimpleNamespace

    from mccad.wire_conductors import earlier_wires, ranked

    first = [np.array([x, 0.0, 0.0]) for x in [0, 20, 40]]
    other = [point + np.array([0, 7, 0]) for point in first]
    occupied = earlier_wires({"run": np.asarray(first)}, [{"name": "run", "od_mm": 2}])
    result = list(ranked([first, other], SimpleNamespace(od_mm=2), 8, None, occupied))
    np.testing.assert_allclose(result[0][0], other)

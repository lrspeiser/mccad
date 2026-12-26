"""Apply one board connector move, check failed alternatives and replay the coupled CAD."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from examples.eda_fit import board, housing, setup
from examples.harness_route import routing
from examples.project_setup import verified_file
from examples.project_transfer import workspace
from mccad.harness import dc_deck, verify_deck

PROJECT = "linked-sensor-module"
CONNECTOR = {"ref": "J1", "side": "front", "pins": {"1": "SENSOR", "2": "GND"}}


def site():
    source = housing(21)
    graph = source["graph"]
    graph["features"]["bracket_blank"] = {"op": "box", "origin": [64, -4, 0], "size": [8, 8, 12]}
    graph["parts"]["bracket"] = {"body": "bracket_blank", "density_kg_m3": 2700}
    graph["occurrences"]["bracket"] = {"part": "bracket", "origin": [0, 21, 0]}
    return source


def back_side_board():
    text = board()
    start, rest = text.split('(footprint "mccad:Edge_Pair"', 1)
    connector, tail = rest.split('(footprint "mccad:Resistor_Pair"', 1)
    return (
        start
        + '(footprint "mccad:Edge_Pair"'
        + connector.replace('"F.', '"B.')
        + '(footprint "mccad:Resistor_Pair"'
        + tail
    )


async def register(call, text):
    raw = text.encode("utf-8")
    source = {"format": "kicad_pcb", "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
    await call("artifact_register", source | {"data_base64": base64.b64encode(raw).decode()})
    return await call("eda_import", {"board": source})


def snapshot(bundle):
    return {key: value for key, value in bundle.items() if key != "handle"}


def reference_circuit(out):
    # Replace each pair of published 20-ohm series elements with one equivalent leg.
    directory = out / "circuit-reference"
    directory.mkdir()
    (directory / "harness.cir").write_text(dc_deck(9, 40, 40, 10))
    actual = verify_deck(directory, 1, 0.1)
    return {
        "reference": "OpenStax University Physics Volume 2, Example 10.2",
        "url": "https://openstax.org/books/university-physics-volume-2/pages/10-2-resistors-in-series-and-parallel",
        "source_v": 9,
        "series_resistance_ohm": 90,
        "expected": {"load_voltage_v": 1, "current_a": 0.1},
        "ngspice": actual,
    }


def pack(out, trace, selected, archive, *, include_reference):
    if include_reference:
        trace["circuit_reference"] = reference_circuit(out)
    report = out / "trace.json"
    report.write_text(json.dumps(trace, indent=2) + "\n")
    index = out / "v2" / selected["run"] / "manifest.json"
    if (
        hashlib.sha256(index.read_bytes()).hexdigest()
        != trace["accepted"]["package_manifest_sha256"]
    ):
        raise ValueError("The archived manifest differs from the accepted preview")
    with ZipFile(
        out / "electromechanical-fixture.zip", "w", ZIP_DEFLATED, compresslevel=6
    ) as output:
        output.write(report, "qualification.json")
        output.write(index, "manifest.json")
        output.write(verified_file(out, archive, archive["name"]), "sensor-module.mccad")
        for name in selected["sha256"]:
            output.write(verified_file(out, selected, name), name)
        if include_reference:
            for name in ("harness.cir", "ngspice.txt"):
                output.write(out / "circuit-reference" / name, "circuit-reference/" + name)


async def replay(out, *, external=False, executable=None):
    out.mkdir(parents=True, exist_ok=False)
    solvers = {
        key: os.environ[key] for key in ("MCCAD_KICAD_CLI", "MCCAD_NGSPICE") if key in os.environ
    }
    async with workspace(out, executable, env=solvers) as call:
        pcb = await register(call, board())
        mirrored = await register(call, back_side_board())
        mirror_check = await call(
            "eda_validate", {"handle": mirrored["handle"], "expected": [CONNECTOR]}
        )
        assert [item["code"] for item in mirror_check["validation"]["issues"]] == [
            "footprint_side_mismatch"
        ]
        first = await call(
            "change_preview", {"project": PROJECT, "key": "initial", "source": site()}
        )
        initial = await call(
            "change_commit",
            {"project": PROJECT, "revision": first["revision"], "preview": first["handle"]},
        )
        base = initial["revision"]
        fit = await call(
            "mcad_ecad_check",
            {
                "handle": pcb["handle"],
                "mechanical": {"kind": "native", "project": PROJECT, "revision": base},
                **setup(),
            },
        )
        assert fit["ecad"]["status"] == "clear"

        rules = routing()
        initial_route = rules | {
            "routes": [
                {
                    "id": "detour",
                    "bend_radius_mm": 4,
                    "via_mm": [
                        [61, 21, 5.6],
                        [61, 33, 5.6],
                        [88, 33, 5.6],
                        [88, 11, 5.6],
                    ],
                }
            ]
        }
        starting_harness = await call("harness_plan", {"handle": fit["handle"], **initial_route})
        assert starting_harness["harness"]["status"] == "clear", starting_harness["harness"]
        settings = {
            "project": PROJECT,
            "base": base,
            "fit": fit["handle"],
            "connector": CONNECTOR,
            "at_mm": [47, 24],
            "wall": "wall",
            "opening": "window",
            "bracket": "bracket",
            "harness": rules,
            "dc": {
                "supply_wire": "signal",
                "return_wire": "return_wire",
                "source_voltage_v": 5,
                "load_ohm": 15,
                "verify_ngspice": external,
            },
            "manufacturing": external,
        }
        crossed = deepcopy(rules)
        crossed["wires"][0]["remote_pin"], crossed["wires"][1]["remote_pin"] = "2", "1"
        swapped = await call(
            "electromechanical_plan", settings | {"key": "swapped-pins", "harness": crossed}
        )
        trapped = await call(
            "electromechanical_plan",
            settings | {"key": "trapped-cable", "harness": rules | {"routes": rules["routes"][:1]}},
        )
        for failed, expected in (
            (swapped, "pin_net_mismatch"),
            (trapped, "harness_cable_interference"),
        ):
            assert not failed["can_commit"] and "harness.cir" not in failed["sha256"]
            issues = [
                issue for route in failed["harness"]["candidates"] for issue in route["issues"]
            ]
            assert any(row["code"] == expected for row in issues), issues
            reviewed = await call("issue_list", {"handle": failed["handle"]})
            assert any(
                row["code"] == expected and row["category"] == "harness"
                for row in reviewed["issues"]
            )
            try:
                await call("electromechanical_commit", {"handle": failed["handle"]})
            except RuntimeError as error:
                assert "ELECTROMECHANICAL_BLOCKED" in str(error)
            else:
                raise AssertionError("A failed electromechanical bundle was accepted")

        selected = await call("electromechanical_plan", settings | {"key": "connector-move"})
        receipt = selected["electromechanical"]
        assert selected["can_commit"], receipt
        assert (
            receipt["old_wall_fit"]["status"] == "conflict" and receipt["fit"]["status"] == "clear"
        )
        assert receipt["move"]["reanchored_endpoints"] == 2
        assert selected["harness"]["selected"] == "clearance"
        assert (await call("project_open", {"project": PROJECT}))["revision"] == base
        accepted = await call("electromechanical_commit", {"handle": selected["handle"]})
        assert accepted == await call("electromechanical_commit", {"handle": selected["handle"]})
        assert (
            accepted["revision"]
            == selected["revision"]
            == receipt["simulation"]["source"]["mechanical"]["revision"]
        )
        assert (
            accepted["board_sha256"]
            == selected["sha256"]["board.kicad_pcb"]
            == receipt["simulation"]["source"]["board_sha256"]
        )
        rebuilt = await call("revision_read", {"project": PROJECT})
        graph = rebuilt["source"]["graph"]
        assert graph["features"]["window"]["origin"] == [49, 6, 2.8]
        assert graph["occurrences"]["bracket"]["origin"] == [0, 11, 0]
        assert rebuilt["metadata"]["electronics"]["board_sha256"] == accepted["board_sha256"]
        if external:
            assert receipt["simulation"]["ngspice"] and receipt["manufacturing_files"]
            assert receipt["validation"]["kicad"]["checks"]["board"]["status"] == "clean"
        archive = await call(
            "project_bundle", {"project": PROJECT, "revision": accepted["revision"]}
        )

    trace = {
        name: snapshot(value)
        for name, value in {
            "initial": starting_harness,
            "mirrored": mirror_check,
            "swapped": swapped,
            "trapped": trapped,
            "selected": selected,
            "accepted": accepted,
            "archive": archive,
        }.items()
    }
    pack(out, trace, selected, archive, include_reference=external)
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app", help="Path to the packaged Outpace executable")
    parser.add_argument(
        "--external", action="store_true", help="run KiCad DRC/fabrication and ngspice"
    )
    args = parser.parse_args()
    print(
        asyncio.run(replay(args.workspace.resolve(), external=args.external, executable=args.app))[
            "accepted"
        ]
    )

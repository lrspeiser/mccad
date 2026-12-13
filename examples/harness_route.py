"""Route a sensor harness around a real CAD guard and check its passive DC loss."""

import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path

from examples.eda_fit import board, housing, setup
from examples.project_transfer import workspace

PROJECT = "sensor-harness-guard"


def guarded_enclosure():
    source = housing(11)
    graph = source["graph"]
    graph["features"]["guard_body"] = {"op": "box", "origin": [64, 8, 0], "size": [8, 8, 12]}
    graph["parts"]["guard"] = {"body": "guard_body", "density_kg_m3": 2700}
    graph["occurrences"]["guard"] = {"part": "guard", "origin": [0, 0, 0]}
    return source


def routing():
    around = [[61, 11, 5.6], [61, 23, 5.6], [88, 23, 5.6], [88, 11, 5.6]]
    return {
        "footprint": "J1",
        "bundle_od_mm": 3,
        "minimum_bend_radius_mm": 4,
        "clearance_mm": 0.5,
        "plug": {
            "length_mm": 3,
            "diameter_mm": 4,
            "service_travel_mm": 7,
            "termination": "Illustrative crimp socket",
            "basis": "Declared plug and straight withdrawal envelope for the demonstration",
        },
        "remote": {
            "name": "sensor connector",
            "at_mm": [106, 11, 5.6],
            "entry_direction": [1, 0, 0],
            "pins": {"1": "SENSOR", "2": "GND"},
            "termination": "Illustrative terminal socket",
        },
        "wires": [
            {
                "id": "signal",
                "source_pin": "1",
                "remote_pin": "1",
                "awg": 26,
                "color": "blue",
                "insulated_od_mm": 1.3,
                "strip_mm": 3,
                "service_allowance_mm": 5,
                "contact_ohm_each_end": 0.005,
            },
            {
                "id": "return_wire",
                "source_pin": "2",
                "remote_pin": "2",
                "awg": 28,
                "color": "black",
                "insulated_od_mm": 1.1,
                "strip_mm": 3,
                "service_allowance_mm": 5,
                "contact_ohm_each_end": 0.005,
            },
        ],
        "routes": [
            {"id": "direct", "bend_radius_mm": 4},
            {"id": "tight", "via_mm": around, "bend_radius_mm": 2},
            {"id": "clearance", "via_mm": around, "bend_radius_mm": 4},
        ],
    }


async def replay(out, executable=None, verify=False):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for this demonstration")
    async with workspace(out, str(executable) if executable else None) as call:
        raw = board().encode()
        source = {
            "format": "kicad_pcb",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
        }
        await call("artifact_register", source | {"data_base64": base64.b64encode(raw).decode()})
        imported = await call("eda_import", {"board": source})
        pcb = await call("eda_plan", {"handle": imported["handle"], "ref": "J1", "at_mm": [47, 24]})
        candidate = await call(
            "change_preview", {"project": PROJECT, "key": "guard", "source": guarded_enclosure()}
        )
        commit = await call(
            "change_commit",
            {"preview": candidate["handle"], "project": PROJECT, "revision": candidate["revision"]},
        )
        fit = await call(
            "mcad_ecad_check",
            {
                "handle": pcb["handle"],
                "mechanical": {
                    "kind": "native",
                    "project": PROJECT,
                    "revision": commit["revision"],
                },
                **setup(),
            },
        )
        assert fit["ecad"]["status"] == "clear", fit["ecad"]
        request = routing() | {"handle": fit["handle"]}
        failed = await call("harness_plan", request | {"routes": request["routes"][:1]})
        assert failed["harness"]["status"] == "blocked", failed["harness"]
        plan = await call("harness_plan", request)
        assert (
            plan["harness"]["status"] == "clear" and plan["harness"]["selected"] == "clearance"
        ), plan["harness"]
        sim = await call(
            "simulation_export",
            {
                "handle": plan["handle"],
                "supply_wire": "signal",
                "return_wire": "return_wire",
                "source_voltage_v": 5,
                "load_ohm": 15,
                "verify_ngspice": verify,
            },
        )
        if verify:
            assert sim["simulation"]["ngspice"]
        if executable:
            await call("desktop_present", {"handle": plan["handle"]})
    events = {
        "board": imported,
        "moved_board": pcb,
        "candidate": candidate,
        "fit": fit,
        "blocked": failed,
        "route": plan,
        "simulation": sim,
    }
    for row in events.values():
        row.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(events, indent=2) + "\n")
    return events


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    parser.add_argument("--ngspice", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(replay(args.workspace.resolve(), args.app_executable, args.ngspice))
    print(
        result["route"]["harness"]["selected"], result["simulation"]["simulation"]["load_voltage_v"]
    )

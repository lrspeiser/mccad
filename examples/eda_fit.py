"""Reposition a routed sensor connector and repair its mechanical opening."""

import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path

from examples.project_transfer import workspace

PROJECT = "sensor-interface-enclosure"


def board():
    return """(kicad_pcb (version 20221018) (generator mccad)
      (general (thickness 1.6)) (paper "A4")
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (35 "F.Paste" user "F.Paste")
              (36 "B.SilkS" user "B.Silkscreen") (37 "F.SilkS" user "F.Silkscreen")
              (38 "B.Mask" user) (39 "F.Mask" user) (44 "Edge.Cuts" user))
      (setup (pad_to_mask_clearance 0))
      (gr_rect (start 0 0) (end 50 35) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
      (net 1 "SENSOR") (net 2 "GND")
      (footprint "mccad:Edge_Pair" (layer "F.Cu") (at 47 14) (attr smd)
        (fp_text reference "J1" (at -3 0) (layer "F.SilkS") (effects (font (size 0.7 0.7) (thickness 0.12))))
        (fp_text value "Sensor_Interface" (at 0 5) (layer "F.Fab") hide (effects (font (size 0.7 0.7) (thickness 0.12))))
        (pad "1" smd rect (at 0 -2) (size 1.6 1.6) (layers "F.Cu" "F.Mask" "F.Paste") (net 1 "SENSOR"))
        (pad "2" smd rect (at 0 2) (size 1.6 1.6) (layers "F.Cu" "F.Mask" "F.Paste") (net 2 "GND")))
      (footprint "mccad:Resistor_Pair" (layer "F.Cu") (at 28 14) (attr smd)
        (fp_text reference "R1" (at -3 0) (layer "F.SilkS") (effects (font (size 0.7 0.7) (thickness 0.12))))
        (fp_text value "10k" (at 0 5) (layer "F.Fab") hide (effects (font (size 0.7 0.7) (thickness 0.12))))
        (pad "1" smd rect (at 0 -2) (size 1.6 1.6) (layers "F.Cu" "F.Mask" "F.Paste") (net 1 "SENSOR"))
        (pad "2" smd rect (at 0 2) (size 1.6 1.6) (layers "F.Cu" "F.Mask" "F.Paste") (net 2 "GND")))
      (footprint "mccad:Mount_3.2" (layer "F.Cu") (at 5 5) (attr exclude_from_pos_files exclude_from_bom)
        (fp_text reference "H1" (at 0 0) (layer "F.SilkS") hide (effects (font (size 0.7 0.7) (thickness 0.12))))
        (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu" "*.Mask")))
      (segment (start 47 12) (end 28 12) (width 0.35) (layer "F.Cu") (net 1))
      (segment (start 47 16) (end 28 16) (width 0.35) (layer "F.Cu") (net 2))
    )\n"""


def housing(port_y):
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {
                "tray": {"op": "box", "origin": [-2, -2, -2], "size": [58, 39, 2]},
                "wall_blank": {"op": "box", "origin": [50, -2, 0], "size": [4, 39, 12]},
                "window": {"op": "box", "origin": [49, port_y - 5, 2.8], "size": [6, 10, 7]},
                "wall": {"op": "cut", "stock": "wall_blank", "tool": "window"},
                "peg": {"op": "cylinder", "origin": [5, 30, 0], "radius": 1.45, "height": 3.6},
            },
            "parts": {
                name: {"body": name, "density_kg_m3": 2700} for name in ("tray", "wall", "peg")
            },
            "occurrences": {
                name: {"part": name, "origin": [0, 0, 0]} for name in ("tray", "wall", "peg")
            },
        },
    }


def setup():
    return {
        "board_pose": {"translation_mm": [0, 0, 2]},
        "board_datum_mm": [0, 35],
        "envelopes": [
            {
                "ref": "J1",
                "size_mm": [8, 7, 4],
                "offset_mm": [1, 0, 0],
                "basis": "Declared connector occupied volume for demonstration",
                "access": {
                    "direction": "+x",
                    "travel_mm": 10,
                    "clearance_mm": 0.5,
                },
            },
            {
                "ref": "R1",
                "size_mm": [2.5, 5, 1],
                "basis": "Declared resistor occupied volume for demonstration",
            },
        ],
        "mounts": [{"hole": "H1", "occurrence": "peg", "min_radial_gap_mm": 0.1}],
    }


async def replay(out, executable=None, kicad=False):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty workspace for the replay")
    async with workspace(out, str(executable) if executable else None) as call:

        async def accept(center, base=None):
            result = await call(
                "change_preview",
                {
                    "project": PROJECT,
                    "key": f"port-{center}",
                    "source": housing(center),
                    "base": base,
                },
            )
            await call(
                "change_commit",
                {"project": PROJECT, "preview": result["handle"], "revision": result["revision"]},
            )
            return result

        async def fit(pcb, revision):
            return await call(
                "mcad_ecad_check",
                {
                    "handle": pcb["handle"],
                    "mechanical": {
                        "kind": "native",
                        "project": PROJECT,
                        "revision": revision["revision"],
                    },
                    **setup(),
                },
            )

        raw = board().encode()
        source = {
            "format": "kicad_pcb",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
        }
        await call("artifact_register", source | {"data_base64": base64.b64encode(raw).decode()})
        imported = await call("eda_import", {"board": source})
        initial_model = await accept(21)
        baseline = await fit(imported, initial_model)
        assert baseline["ecad"]["status"] == "clear", baseline["ecad"]
        moved = await call(
            "eda_plan", {"handle": imported["handle"], "ref": "J1", "at_mm": [47, 24]}
        )
        assert moved["eda_change"]["reanchored_endpoints"] == 2
        mismatch = await fit(moved, initial_model)
        assert {row["code"] for row in mismatch["ecad"]["issues"]} == {
            "connector_access_blocked",
            "solid_interference",
        }
        revised_model = await accept(11, initial_model["revision"])
        final = await fit(moved, revised_model)
        assert final["ecad"]["issue_count"] == 0
        checked = await call(
            "eda_validate",
            {
                "handle": moved["handle"],
                "kicad": kicad,
                "expected": [
                    {
                        "ref": "J1",
                        "side": "front",
                        "pins": {"1": "SENSOR", "2": "GND"},
                    }
                ],
            },
        )
        assert not checked["validation"]["issues"]
        exported = await call("eda_export", {"handle": moved["handle"], "manufacturing": kicad})
        if kicad:
            assert checked["validation"]["kicad"]["checks"]["board"]["status"] == "clean", checked[
                "validation"
            ]
            assert exported["export"]["fabrication_files"]
        if executable:
            await call("desktop_present", {"handle": final["handle"]})
    receipts = {
        "imported": imported,
        "initial_model": initial_model,
        "baseline": baseline,
        "moved": moved,
        "mismatch": mismatch,
        "revised_model": revised_model,
        "final": final,
        "checked": checked,
        "exported": exported,
    }
    for receipt in receipts.values():
        receipt.pop("handle", None)
    (out / "trace.json").write_text(json.dumps(receipts, indent=2) + "\n")
    return receipts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--app-executable", type=Path)
    parser.add_argument("--kicad", action="store_true")
    args = parser.parse_args()
    print(
        asyncio.run(replay(args.workspace.resolve(), args.app_executable, args.kicad))["final"][
            "ecad"
        ]
    )

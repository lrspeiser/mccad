"""An illustrative two-resistor board. All dimensions in mm, local KiCad coordinates."""

import csv
import itertools
import os
import re
import subprocess
from pathlib import Path

from .study import BOARD, DIVIDERS, LOAD_OHM, VIN

# Connectivity is shared by the layout, BOM and SPICE emitter.
NETS = ("0", "vin", "sense")
RESISTORS = (("R1", 8, "vin", "sense"), ("R2", 16, "sense", "0"))
TESTPOINTS = (("TP1", 2, "vin"), ("TP2", 12, "sense"), ("TP3", 22, "0"))


def board_text(r):
    w, h = BOARD["length_mm"], BOARD["width_mm"]
    y = h / 2
    lines = [
        "(kicad_pcb (version 20221018) (generator mccad)",
        f'(general (thickness {BOARD["height_mm"]})) (paper "A4")',
        '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (35 "F.Paste" user "F.Paste")',
        '(37 "F.SilkS" user "F.Silkscreen") (39 "F.Mask" user) (44 "Edge.Cuts" user))',
        "(setup (pad_to_mask_clearance 0))",
        f'(gr_rect (start 0 0) (end {w} {h}) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))',
    ]
    # "0" is a named ground net. KiCad net number 0 is reserved for no connection.
    code = {net: n for n, net in enumerate(NETS, 1)}
    lines.extend(f'(net {n} "{net}")' for net, n in code.items())
    centers = {net: [] for net in NETS}

    def footprint(ref, x, value, pads):
        lines.append(f'(footprint "mccad:{value}" (layer "F.Cu") (at {x} {y}) (attr smd)')
        for kind, text, dy in [("reference", ref, -2), ("value", value, 2)]:
            lines.append(
                f'(fp_text {kind} "{text}" (at 0 {dy}) (layer "F.SilkS") '
                "(effects (font (size 0.55 0.55) (thickness 0.1))))"
            )
        for number, (dx, net) in enumerate(pads, 1):
            paste = '"F.Paste"' if len(pads) > 1 else ""
            lines.append(
                f'(pad "{number}" smd rect (at {dx} 0) (size 1.4 1.8) '
                f'(layers "F.Cu" "F.Mask" {paste}) (net {code[net]} "{net}"))'
            )
            centers[net].append(x + dx)
        lines.append(")")

    for ref, x, left, right in RESISTORS:
        footprint(ref, x, str(r), [(-1.6, left), (1.6, right)])
    for ref, x, net in TESTPOINTS:
        footprint(ref, x, "TP", [(0, net)])
    for net, points in centers.items():
        ordered = sorted(points)
        for a, b in itertools.pairwise(ordered):
            lines.append(
                f"(segment (start {a} {y}) (end {b} {y}) (width 0.3) "
                f'(layer "F.Cu") (net {code[net]}))'
            )
    return "\n".join(lines + [")", ""])


def write_electronics(root: Path, part):
    r = DIVIDERS[part.divider]
    (root / "divider.kicad_pcb").write_text(board_text(r))
    lines = ["Outpace nominal receiver test", f"Vsrc vin 0 {VIN}"]
    lines.extend(f"{ref} {a} {b} {r}" for ref, _, a, b in RESISTORS)
    lines.extend(
        [
            f"Rload sense 0 {LOAD_OHM}",
            ".op",
            f".dc Vsrc 0 {VIN} 0.1",
            ".print dc v(sense) i(Vsrc)",
            ".end",
            "",
        ]
    )
    (root / "divider.cir").write_text("\n".join(lines))
    with (root / "bom.csv").open("w", newline="") as fp:
        out = csv.writer(fp)
        out.writerow(["ref", "quantity", "item", "note"])
        out.writerow(["M1", 1, part.material, "custom carrier, synthetic stock"])
        out.writerow(["PCB1", 1, "bare PCB", "assembly mass includes R1 and R2"])
        for ref, *_ in RESISTORS:
            out.writerow([ref, 1, part.divider, f"{r} ohm 1%, illustrative 1206 land pattern"])


def verify_nominal(root, part, *, surface_c=None):
    """Run our own generated divider deck only. Never execute an uploaded netlist."""
    try:
        run = subprocess.run(
            ["ngspice", "-n", "-b", "divider.cir"],
            cwd=root,
            env={k: v for k, v in os.environ.items() if k != "MCCAD_TOKEN"},
            text=True,
            capture_output=True,
            check=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError("ngspice failed or unavailable on PATH") from e
    match = re.search(r"^\s*sense\s+([-+.0-9eE]+)\s*$", run.stdout, re.MULTILINE)
    if not match:
        raise RuntimeError("missing DC operating point")
    measured = float(match.group(1))
    expected = VIN / (2 + DIVIDERS[part.divider] / LOAD_OHM)
    if abs(measured - expected) > 1e-5:
        raise ArithmeticError("ngspice disagrees with loaded divider")
    result = {"sense_v": measured, "expected_v": expected, "source_v": VIN, "case": "nominal DC"}
    if surface_c is not None:
        node = re.search(r"^\s*surface\s+([-+.0-9eE]+)\s*$", run.stdout, re.MULTILINE)
        if not node or abs(float(node.group(1)) - surface_c) > 1e-4:
            raise ArithmeticError("ngspice disagrees with uniform convection model")
        result["surface_c"] = float(node.group(1))
    return result

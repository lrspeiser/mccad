"""Electrical and dimensional outputs share J1's position with the enclosure compiler."""

import json
from pathlib import Path

from .enclosure import NETS, PCB_HOLES, PITCH, RESISTORS, Enclosure, estimates
from .study import DIVIDERS, LOAD_OHM, VIN


def circuit(s):
    x = s.port_x_mm
    parts = [
        {
            "ref": "J1",
            "value": "J1_3",
            "x": x,
            "y": 5,
            "pads": [(-PITCH, "vin"), (0, "sense"), (PITCH, "0")],
        }
    ]
    for ref, dx, left, right in RESISTORS:
        parts.append(
            {
                "ref": ref.upper(),
                "value": str(DIVIDERS[s.divider]),
                "x": x + dx,
                "y": 14,
                "pads": [(-1.25, left), (1.25, right)],
            }
        )
    return parts


def pcb(s):
    lines = [
        "(kicad_pcb (version 20221018) (generator mccad)",
        '(general (thickness 1.6)) (paper "A4")',
        '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (35 "F.Paste" user "F.Paste")',
        '(37 "F.SilkS" user "F.Silkscreen") (39 "F.Mask" user) (44 "Edge.Cuts" user))',
        "(setup (pad_to_mask_clearance 0))",
        '(gr_rect (start 0 0) (end 60 40) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))',
    ]
    code = {net: i for i, net in enumerate(NETS, 1)}
    lines.extend(f'(net {i} "{net}")' for net, i in code.items())
    terminals = {n: [] for n in NETS}
    for p in circuit(s):
        ref, x, y = p["ref"], p["x"], 40 - p["y"]
        kind = "connector" if ref == "J1" else "chip"
        lines.append(f'(footprint "mccad:{kind}" (layer "F.Cu") (at {x} {y}) (attr smd)')
        for field, text, offset in [("reference", ref, -2.4), ("value", p["value"], 2.4)]:
            lines.append(
                f'(fp_text {field} "{text}" (at 0 {offset}) (layer "F.SilkS") '
                "(effects (font (size 0.6 0.6) (thickness 0.1))))"
            )
        for i, (dx, net) in enumerate(p["pads"], 1):
            size = "1.8 2.4" if ref == "J1" else "1 1.25"
            lines.append(
                f'(pad "{i}" smd rect (at {dx} 0) (size {size}) '
                f'(layers "F.Cu" "F.Mask" "F.Paste") (net {code[net]} "{net}"))'
            )
            terminals[net].append((x + dx, y))
        lines.append(")")
    for i, (x, y) in enumerate(PCB_HOLES, 1):
        lines.append(
            f'(footprint "mccad:NPTH" (layer "F.Cu") (at {x} {40 - y}) '
            "(attr exclude_from_pos_files exclude_from_bom) "
            f'(fp_text reference "H{i}" (at 0 0) (layer "F.SilkS") hide '
            "(effects (font (size 0.6 0.6) (thickness 0.1)))) "
            '(pad "" np_thru_hole circle (at 0 0) (size 3 3) (drill 3) (layers "*.Cu" "*.Mask")))'
        )
    for net, points in terminals.items():
        start = points[0]
        for end in points[1:]:
            lines.append(
                f"(segment (start {start[0]} {start[1]}) (end {end[0]} {end[1]}) "
                f'(width 0.3) (layer "F.Cu") (net {code[net]}))'
            )
            start = end
    return "\n".join(lines + [")", ""])


def drawing(s):
    """Assembly reference views in one physical coordinate system, rendered as static SVG."""
    w, d, h, t, c = s.width_mm, s.depth_mm, s.height_mm, s.wall_mm, s.clearance_mm
    bx, by, bz = s.board_origin
    x = bx + s.port_x_mm
    y = 935
    k = min(7, 740 / w, 510 / d, 195 / (h + 3.6))
    z = bz + 1.6
    left = 60
    bottom = 655
    data = estimates(s)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 1030" width="1200" height="1030">',
        "<title>Instrument enclosure, dimensions in mm</title>",
        '<rect width="1200" height="1030" fill="#f8fafb"/>',
        '<g font-family="Arial, Helvetica, sans-serif" fill="#153346">',
    ]

    def label(x, y, text, size=18, bold=False):
        svg.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}">{text}</text>'
        )

    def rect(x, y, a, b, fill):
        svg.append(
            f'<rect x="{x}" y="{y}" width="{a}" height="{b}" fill="{fill}" stroke="#183c50" stroke-width="0.24"/>'
        )

    def hole(x, y, r, fill):
        svg.append(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="#163b50" stroke-width="0.2"/>'
        )

    label(56, 56, "Instrument enclosure", 34, True)
    label(56, 91, "Assembly reference   /   Dimensions in mm   /   Exploratory design", 18)
    label(56, 131, "01    PLAN   ·   LID REMOVED", 16, True)
    label(56, 705, "02    FRONT   ·   LID FITTED", 16, True)
    svg.append(f'<g transform="translate({left},{bottom}) scale({k},{-k})">')
    rect(0, 0, w, d, "#94acbf")
    rect(t, t, w - 2 * t, d - 2 * t, "#e1eaf0")
    for a, b in s.lid_holes:
        hole(a, b, 3, "#b2c6d4")
        hole(a, b, 1.1, "#fff")
    rect(bx, by, 60, 40, "#8cc5ae")
    for a, b in PCB_HOLES:
        hole(bx + a, by + b, 2.25, "#dce7eb")
        hole(bx + a, by + b, 0.9, "#455e71")
    rect(x - 6, -2, 12, 14, "#e6ac5c")
    for _, offset, *_ in RESISTORS:
        rect(x + offset - 1, by + 14 - 0.625, 2, 1.25, "#233b4f")
    svg.append("</g>")
    svg.append(f'<g transform="translate({left},{y}) scale({k},{-k})">')
    rect(0, 0, w, h, "#94acbf")
    rect(x - 6 - c, z - c, 12 + 2 * c, h - z + c, "#fff")
    rect(x - 6, z, 12, 6, "#e6ac5c")
    rect(x - 6, z + 6 + c, 12, h - z - 6 - c, "#c4d6e3")
    rect(0, h, w, 2, "#c4d6e3")
    for a in sorted({a for a, _ in s.lid_holes}):
        rect(a - 2.25, h + 2, 4.5, 1.6, "#496178")
    svg.append("</g>")
    for yy in (bottom, y):
        svg.append(
            f'<path d="M{left + k * x} {yy - 155} v190" stroke="#9a4c0c" stroke-width="1.5" stroke-dasharray="5 6"/>'
        )
    for yy, heading, lines in [
        (
            160,
            "Envelope",
            [
                f"{w:g} × {d:g} × {h + 2:g} excluding heads",
                f"{t:g} wall and floor, 2 lid",
                f"{s.material.title()}   /   {data['mass_g']:.2f} g",
            ],
        ),
        (
            350,
            "Board",
            [
                "60 × 40 × 1.6 substrate",
                f"Origin at ({bx:g}, {by:g}, {bz:g})",
                "4 × Ø3 on 52 × 32 centers",
                "R1 and R2 above J1",
            ],
        ),
        (
            570,
            "Connector J1",
            [
                f"Center from left wall   {x:g}",
                f"Center from PCB left   {s.port_x_mm:g}",
                f"Bottom above base   {z:g}",
                f"Opening   {12 + 2 * c:g} × {6 + 2 * c:g}",
                f"Clearance per side   {c:g}",
            ],
        ),
        (
            825,
            "Assembly",
            [
                "Drop board into open tray",
                "Secure with four screws",
                "Lower lid over connector",
                "Fit four lid screws",
            ],
        ),
    ]:
        label(849, yy, heading, 22, True)
        for i, line in enumerate(lines):
            label(849, yy + 35 + 30 * i, line, 17)
    label(
        56,
        1000,
        "Dashed line marks J1 center. Component envelopes and fasteners are simplified.",
        16,
    )
    return "\n".join(svg + ["</g></svg>", ""])


def emit(root: Path, s: Enclosure, *, mounted=False):
    (root / "board.kicad_pcb").write_text(pcb(s))
    (root / "reference.svg").write_text(drawing(s))
    components = circuit(s)
    (root / "electrical.json").write_text(
        json.dumps(
            {
                "components": components,
                "units": "mm",
                "frame": "board bottom-left, y toward rear, KiCad y = 40 - y",
                "connector_pin_order": NETS,
                "resistance_ohm": DIVIDERS[s.divider],
            },
            indent=2,
        )
        + "\n"
    )
    lines = ["Outpace enclosure, nominal divider", f"Vsrc vin 0 {VIN}"]
    for p in components[1:]:
        a, b = (pad[1] for pad in p["pads"])
        lines.append(f"{p['ref']} {a} {b} {p['value']}")
    lines.extend(
        [
            f"Rload sense 0 {LOAD_OHM}",
            "* Thermal analogy. Node V = deg C, current A = W, resistance = K/W.",
            f"Vamb ambient 0 {s.ambient_c}",
            f"Rconv surface ambient {1 / (s.film_w_m2k * estimates(s, mounted=mounted)['outer_area_m2']):.12g}",
            f"Bheat 0 surface I={s.auxiliary_heat_w}+(v(vin,sense)*v(vin,sense)+v(sense)*v(sense))/{DIVIDERS[s.divider]}",
            ".op",
            f".dc Vsrc 0 {VIN} 0.1",
            ".print dc v(sense) i(Vsrc) v(surface)",
            ".end",
            "",
        ]
    )
    (root / "divider.cir").write_text("\n".join(lines))

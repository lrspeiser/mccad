"""Dimensioned top view for a generated plate. Use the DXF and drill schedule for coordinates."""

from xml.sax.saxutils import escape


def drawing(layout, brief, mass):
    w, d = layout["width_mm"], layout["depth_mm"]
    stock, cut = layout["sheet"], layout["cut_plan"]
    scale = min(603 / w, 410 / d)
    left, base = 361 - w * scale / 2, 321 + d * scale / 2
    right, top = left + w * scale, base - d * scale
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 640" width="1080" height="640">',
        "<title>Mounting plate · top view and equipment positions in millimetres</title>",
        '<rect width="1080" height="640" fill="#f7f9fb"/>',
        '<path d="M0 70H1080 M0 574H1080 M720 70V574" stroke="#becad4" fill="none"/>',
    ]
    ink, muted = "#172e41", "#536a80"
    colors = ["#0b7368", "#275cba", "#aa4c1f", "#6f41ae"]

    def label(x, y, value, size=14, color=ink, weight=500, anchor="start"):
        lines.append(
            f'<text x="{x}" y="{y}" font-family="Arial, sans-serif" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}">{escape(str(value))}</text>'
        )

    def line(x, y, u, v):
        lines.append(f'<path d="M{x} {y} L{u} {v}" stroke="#7990a3"/>')

    label(31, 43, "Mounting plate", 26, ink, 700)
    label(1046, 42, "TOP VIEW   /   MILLIMETRES   /   DESIGN REVIEW", 14, muted, 700, "end")
    lines.append(
        f'<rect x="{left}" y="{top}" width="{w * scale}" height="{d * scale}" fill="white" stroke="{ink}" stroke-width="2"/>'
    )
    line(left, top - 13, right, top - 13)
    for x in (left, right):
        line(x, top - 18, x, top - 6)
    label(361, top - 20, f"{w:g} mm", 14, muted, 600, "middle")
    line(left - 13, top, left - 13, base)
    for y in (top, base):
        line(left - 18, y, left - 6, y)
    lines.append(f'<g transform="translate({left - 21} 321) rotate(-90)">')
    label(0, 0, f"{d:g} mm", 14, muted, 600, "middle")
    lines.append("</g>")
    label(left, base + 23, "(0, 0)", 12, muted)
    label(749, 110, "EQUIPMENT ENVELOPES", 14, muted, 700)
    devices = {a.id: a for a in brief.devices}
    for i, p in enumerate(layout["placements"]):
        x = left + p["x_mm"] * scale
        y = base - p["y_mm"] * scale
        a, b = p["width_mm"] * scale, p["depth_mm"] * scale
        tone = colors[i]
        lines.append(
            f'<rect x="{x}" y="{y - b}" width="{a}" height="{b}" fill="{tone}" fill-opacity=".08" stroke="{tone}" stroke-width="1.4" stroke-dasharray="6 4"/>'
        )
        tag = chr(65 + i)
        if min(a, b) > 32:
            label(x + a / 2, y - b / 2 + 7, tag, 21, tone, 700, "middle")
        row = 149 + 60 * i
        part = devices[p["id"]]
        label(750, row, tag, 18, tone, 700)
        label(780, row, p["id"], 16, ink, 700)
        label(1045, row, f"{p['rotation_deg']}°", 15, muted, 600, "end")
        label(
            780,
            row + 21,
            f"{getattr(part, 'sku', 'Custom')}   /   XY  {p['x_mm']:g}, {p['y_mm']:g}",
            14,
            muted,
        )
    for h in layout["holes"]:
        x, y = left + h["x_mm"] * scale, base - h["y_mm"] * scale
        r = h["diameter_mm"] * scale / 2
        lines.append(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="white" stroke="{ink}" stroke-width="1.3"/>'
        )
        line(x - r - 2, y, x + r + 2, y)
        line(x, y - r - 2, x, y + r + 2)
    line(748, 375, 1046, 375)
    label(749, 409, "PLATE AND STOCK", 14, muted, 700)
    batch = f"{cut['quantity']} plate" + ("s" if cut["quantity"] != 1 else "")
    batch += f" / {cut['sheets']} sheet" + ("s" if cut["sheets"] != 1 else "")
    for i, (name, value) in enumerate(
        [
            ("Sheet", f"{stock['vendor']} {stock['sku']}"),
            ("Nominal model", f"{stock['thickness_mm']:g} mm"),
            ("Plate mass", f"{mass:.2f} g"),
            ("Through holes", str(len(layout["holes"]))),
            ("Batch", batch),
        ]
    ):
        label(749, 439 + 26 * i, name, 15, muted)
        label(1045, 439 + 26 * i, value, 15, ink, 600, "end")
    label(
        31,
        612,
        "Dashed outlines include clearance. XY locates the lower left after rotation. See drill.csv for hole centres.",
        15,
        muted,
    )
    label(1046, 612, "Outpace", 18, ink, 700, "end")
    return "\n".join(lines + ["</svg>", ""])

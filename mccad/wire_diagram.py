"""Readable pin schedule and a static SVG generated from the CAD evidence."""

import csv
import io
from html import escape


def diagram(report):
    routes = report["routes"]
    made = [r for r in routes if "blocked" not in r]
    declared = sum(r["mapping"] == "declared" for r in made)
    report["summary"] = (
        f"{len(made)} of {len(routes)} wires modeled · {declared} declared mappings · {len(report['motion'])} motion studies · review only"
    )
    rows = []
    for wire in routes:
        name = wire["name"]
        flags = set()
        if wire.get("blocked"):
            flags.add("blocked")
        if wire.get("extra_mm"):
            flags.add("extra length unmodeled")
        if wire.get("loop_mm"):
            flags.add("loop flex unverified")
        if wire.get("review"):
            flags.add("geometry")
        if name in report["fit"].get("proximity", {}):
            flags.add("clearance")
        if name in report["fit"].get("wire_contacts", {}):
            flags.add("wire contact")
        for move in report["motion"]:
            flags.update(move["flags"].get(name, []))
        if not report["motion"]:
            flags.add("no motion data")
        guess = wire["mapping"] != "declared"
        suffix = " ?" if guess else ""
        status = wire["mapping"]
        if flags:
            status += " · " + ", ".join(sorted(flags))
        rows.append(
            {
                "name": name + " · " + wire["net"],
                "start": wire["start_pin"] + suffix,
                "end": wire["end_pin"] + suffix,
                "status": status,
                "flagged": guess or bool(flags),
            }
        )
    report["schematic"] = {
        "modeled": len(made),
        "declared": declared,
        "total": len(routes),
        "rows": rows,
    }
    report["unresolved"].append(
        "No continuity, load, protection, manufacturer pinout or as-built confirmation. A declared pin follows the input schedule. A and B are provisional contact indices on inferred nets."
    )
    if not declared and routes:
        report["unresolved"].append(
            "No confirmed bus endpoints or controller connections. Check each terminal and the network plan before assigning devices."
        )


def schedule(report):
    f = io.StringIO()
    out = csv.writer(f)
    out.writerow(
        ["wire", "network", "from", "to", "mapping", "model_mm", "proposed_extra_mm", "review"]
    )
    for w, r in zip(report["routes"], report["schematic"]["rows"]):
        values = [
            w["name"],
            w["net"],
            w["start_pin"],
            w["end_pin"],
            w["mapping"],
            w.get("length_mm", ""),
            w["extra_mm"],
            r["status"],
        ]
        out.writerow(
            [
                "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                for v in values
            ]
        )
    return f.getvalue()


def svg(report):
    rows = report["schematic"]["rows"]
    h = 176 + 74 * len(rows)
    chunks = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="{h}" viewBox="0 0 1160 {h}" font-family="Helvetica, sans-serif">',
        '<rect width="100%" height="100%" fill="#101c24"/>',
    ]

    def label(x, y, txt, size=16, color="#e9f4fa", anchor="start"):
        chunks.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}">{escape(txt)}</text>'
        )

    label(28, 38, "Electrical  /  Pin schematic", 26)
    label(28, 72, report["summary"], 18, "#51dfcf")
    label(
        28,
        102,
        "? = estimated terminal. A and B indicate position only. Lines show proposed connectivity. No installation approval.",
        15,
        "#f8cb81",
    )
    for i, r in enumerate(rows):
        y = 146 + 74 * i
        color = "#52dfd1" if not r["flagged"] else "#f4be6a"
        dash = ' stroke-dasharray="7 6"' if r["flagged"] else ""
        chunks.append(f'<path d="M325 {y}H835" stroke="{color}" stroke-width="2"{dash}/>')
        for x in (325, 835):
            chunks.append(f'<circle cx="{x}" cy="{y}" r="4" fill="{color}"/>')
        for x, field, align in [(312, "start", "end"), (848, "end", "start")]:
            label(x, y + 5, r[field], min(16, 430 / len(r[field])), anchor=align)
        label(580, y - 8, r["name"], min(16, 730 / len(r["name"])), anchor="middle")
        label(580, y + 22, r["status"], 14, color, "middle")
    return "".join(chunks) + "</svg>"

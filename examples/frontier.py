"""Generate the README's static engineering figure from the saved frontier."""

import json
from pathlib import Path

from mccad.study import Part

root = Path(__file__).parent
rows = json.loads((root / "result/front.json").read_text())
svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 438" width="960" height="438">',
    "<title>Carrier study, 20 non-dominated designs</title>",
    '<rect width="960" height="438" fill="#f6f8fb" rx="12"/>',
    '<g font-family="Arial, Helvetica, sans-serif" fill="#102b45">',
]
colors = {"tee": "#a84615", "channel": "#007967", "box": "#3055b0", "plate": "#5b6370"}


def label(x, y, text, size=15, weight=400, anchor="start", color="#102b45"):
    svg.append(
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{color}">{text}</text>'
    )


def point(row):
    m = row["metrics"]
    return 66 + 6.2 * (m["mass_g"] - 10), 349 - 550 * m["tip_mm"]


label(30, 40, "How much stiffness does extra mass buy?", 25, 700)
label(31, 66, "20 tradeoffs from 1,248 carrier and circuit combinations", 16)
label(66, 96, "Beam estimate of tip deflection (mm)", 14, 700)
for i in range(5):
    y = 349 - i * 55
    svg.append(f'<path d="M66 {y}H624" stroke="#c7d1db"/>')
    label(54, y + 5, f"{i / 10:.1f}", 14, anchor="end")
for m in range(10, 101, 10):
    label(66 + 6.2 * (m - 10), 373, m, 14, anchor="middle")
label(345, 403, "Total mass (g)", 15, 700, "middle")
for j, r in enumerate(rows):
    x, y = point(r)
    color = colors[r["part"]["family"]]
    if j in [0, 4, 8]:
        svg.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="8" fill="none" stroke="{color}" stroke-width="1.5"/>'
        )
    svg.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4.4" fill="{color}" stroke="#fff"/>')
svg.append('<path d="M659 84V399" stroke="#c7d1db"/>')
label(685, 99, "Selected cross sections", 16, 700)
for j, y in [(0, 157), (4, 248), (8, 339)]:
    p = Part(**rows[j]["part"])
    m = rows[j]["metrics"]
    color = colors[p.family]
    for yy, z, w, h in p.rectangles():
        svg.append(
            f'<rect x="{718 + (yy - w / 2) * 3}" y="{y - 18 - (z + h / 2) * 3}" width="{w * 3}" height="{h * 3}" fill="{color}"/>'
        )
    label(773, y - 3, p.family.title(), 18, 700, color=color)
    label(773, y + 19, f"{m['mass_g']:.2f} g · {m['tip_mm']:.3f} mm", 15)
svg.append("</g></svg>")
(root / "frontier.svg").write_text("\n".join(svg) + "\n")

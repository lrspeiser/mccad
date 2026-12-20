"""Create an optional, dimensioned cross-section of an actual positive-volume witness."""

from html import escape
from math import dist

import cadquery as cq

from .solids import extents


def section(root, pair, shapes, at, unit, overlap, direction=None):
    common = shapes[0].intersect(shapes[1])
    solid = max(common.Solids(), key=lambda s: s.Volume())
    center = solid.Center().toTuple()
    # Slice across the strongest overlap section. Never substitute projected boxes.
    choices = []
    for axis in range(3):
        plane = cq.Face.makePlane(40000, 40000, center, tuple(int(j == axis) for j in range(3)))
        cut = solid.intersect(plane)
        choices.append(
            (cut.Area() * (1 - abs(direction[axis])) if direction else cut.Area(), axis, plane)
        )
    area, axis, plane = max(choices)
    if area <= 1e-8:
        return
    u, v = (i for i in range(3) if i != axis)
    sets = [extents(s.intersect(plane)) for s in shapes]
    lo, hi = [[fn(b[i + d] for b in sets[:2]) for i in (u, v)] for d, fn in [(0, min), (3, max)]]
    scale = min(900 / max(hi[0] - lo[0], 1), 375 / max(hi[1] - lo[1], 1))
    elements = []

    def path(shape, color):
        cut = shape.intersect(plane)
        commands = []
        for wire in cut.Wires():
            if not wire.IsClosed():
                continue
            points, _ = wire.sample(700)
            if not points:
                continue
            pts = [
                (
                    500 + (q.toTuple()[u] - (lo[0] + hi[0]) / 2) * scale,
                    303 - (q.toTuple()[v] - (lo[1] + hi[1]) / 2) * scale,
                )
                for q in points
            ]
            if dist(pts[0], pts[-1]) > max(4, wire.Length() * scale / 100):
                continue
            commands.append("M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in pts) + " Z")
        if not commands:
            raise ValueError("No section at witness")
        elements.append(
            f'<path d="{" ".join(commands)}" fill="{color}" fill-opacity="0.83" fill-rule="evenodd" stroke="{color}" stroke-width="1.5"/>'
        )

    colors = ["#46d7c4", "#99aedb", "#ff735a"]
    for shape, color in zip([*shapes, common], colors, strict=True):
        path(shape, color)
    names = [escape(k.replace("_", " ")) for k in pair]
    legend = "".join(
        f'<circle cx="{x}" cy="78" r="7" fill="{color}"/><text x="{x + 17}" y="85" font-size="20">{name}</text>'
        for x, name, color in zip(
            (40, 380, 700), [*names, f"{overlap:,.2f} mm³ overlap"], colors, strict=True
        )
    )
    text = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 560">
    <rect width="1000" height="560" fill="#0e1a20"/><g fill="#e2edf0" font-family="system-ui,sans-serif">
    <text x="32" y="41" font-size="26" font-weight="600">Interference at {at:.3f} {unit} of primary travel</text>
    {legend}{"".join(elements)}
    <text x="32" y="534" fill="#9cb4bf" font-size="17">STEP section at {"XYZ"[axis]} = {center[axis]:.3f} mm · {"XYZ"[u]} right / {"XYZ"[v]} up · Sampled collision position</text>
    </g></svg>"""
    (root / "witness.svg").write_text(text, encoding="utf-8")

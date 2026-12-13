"""Project the checked STEP bodies through OCCT's hidden-line algorithm, without a display."""

import re
from xml.etree import ElementTree

import cadquery as cq
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt


def view(solids, direction, center, color):
    raw = cq.exporters.getSVG(
        cq.Compound.makeCompound(list(solids)),
        {
            "width": 660,
            "height": None,
            "marginLeft": 4,
            "marginTop": 4,
            "showAxes": False,
            "showHidden": False,
            "projectionDir": direction,
            "strokeColor": color,
        },
    )
    drawing = ElementTree.fromstring(raw)
    height = float(drawing.attrib["height"])
    angle = 180 if gp_Ax2(gp_Pnt(), gp_Dir(*direction)).YDirection().Z() < 0 else 0
    factor = min(1, 470 / height)
    # The exporter emits only paths in the requested visible-edge group.
    group = drawing[0]
    paths = []
    for node in group.iter("{http://www.w3.org/2000/svg}path"):
        path = re.sub(
            r"-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?",
            lambda m: str(round(float(m[0]), 4)),
            node.attrib["d"],
        )
        paths.append(f'<path d="{path}"/>')
    width = float(group.attrib["stroke-width"]) * 1.24 / factor
    return f"""<g transform="translate({center - 330 * factor} {340 - height * factor / 2}) scale({factor}) rotate({angle} 330 {height / 2})">
    <g transform="{group.attrib["transform"]}" fill="none" stroke="rgb({",".join(map(str, color))})" stroke-width="{width}" stroke-linejoin="round">
    {"".join(paths)}</g></g>"""


def overview(spec, objects, mass_g):
    # Aim toward the connector face, keeping plate normal up.
    direction = {
        "front": (1, -1.8, 0.94),
        "right": (1.8, 1, 0.94),
        "rear": (-1, 1.8, 0.94),
        "left": (-1.8, -1, 0.94),
    }[spec.site.exit_side]
    assembled = view(objects.values(), direction, 362, (20, 48, 73))
    exploded = []
    for key, shape in objects.items():
        if not key.startswith("unit_1_"):
            continue
        item = key.removeprefix("unit_1_")
        if item.startswith("joint_"):
            lift = {"bolt": 26, "upper": 10, "lower": -10, "nut": -20}[item.split("_")[-1]]
        elif item == "base":
            lift = 0
        elif item == "lid":
            lift = 109
        elif item.startswith("lid_screw"):
            lift = 128
        elif item.startswith("board_screw"):
            lift = 74
        else:
            lift = 56
        exploded.append(shape.translate((0, 0, lift)))
    detail = view(exploded, direction, 1082, (7, 103, 103))
    w, d = spec.site.spans
    s = spec.housing
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="690" viewBox="0 0 1440 690">
    <title>Installed instrument assembly and first module exploded along the plate normal</title>
    <rect width="1440" height="690" fill="#f7fafc"/>
    <path d="M0 82H1440 M720 0V605 M0 605H1440" stroke="#bdcdda"/>
    <g fill="#0.944b" font-family="Arial, sans-serif">
    <g font-size="26" font-weight="bold">
    <text x="34" y="51">01   Installed assembly</text>
    <text x="754" y="51">02   Exploded module</text>
    </g>
    <g font-size="17" text-anchor="end">
    <text x="688" y="50">{len(objects)} solids   /   {mass_g:.2f} g</text>
    <text x="1406" y="50">M4 × {spec.bolt_mm} mm   /   4 joints</text>
    </g>
    {assembled}{detail}
    <g font-size="19">
    <text x="34" y="644">Panel   {w:g} × {d:g} × {spec.sheet.thickness_mm:g} mm</text>
    <text x="754" y="644">Tray   {s.width_mm:g} × {s.depth_mm:g} × {s.height_mm:g} mm</text>
    </g>
    <g font-size="15" fill="#546b7e">
    <text x="34" y="669">Frame pitch   {spec.site.frame_pitch_x_mm:g} × {spec.site.frame_pitch_y_mm:g} mm   /   Cable exit   {spec.site.exit_side}</text>
    <text x="754" y="669">Exploded spacing is illustrative. See installation.json for installed coordinates.</text>
    </g></g></svg>
"""

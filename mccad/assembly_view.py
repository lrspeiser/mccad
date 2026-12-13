"""Project the checked STEP bodies through OCCT's hidden-line algorithm, without a display."""

import cadquery as cq
from OCP.BRep import BRep_Tool
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopoDS import TopoDS


def view(solids, direction, center, color):
    # Analytic HLR crashed while projecting an assembled bolted panel.
    # Project a preview mesh, leaving STEP verification and production geometry intact.
    system = gp_Ax2(gp_Pnt(), gp_Dir(*direction))
    shape = cq.Compound.makeCompound(list(solids))
    shape.mesh(0.02, 0.13)
    projector = HLRBRep_PolyAlgo()
    projector.Load(shape.wrapped)
    projector.Projector(HLRAlgo_Projector(system))
    projector.Update()
    visible = HLRBRep_PolyHLRToShape()
    visible.Update(projector)
    sign = 1 if system.YDirection().Z() >= 0 else -1
    segments = set()
    for compound in (visible.VCompound(), visible.OutLineVCompound()):
        if compound.IsNull():
            continue
        edges = TopExp_Explorer(compound, TopAbs_EDGE)
        while edges.More():
            edge = TopoDS.Edge_s(edges.Current())
            ends = [
                BRep_Tool.Pnt_s(v) for v in (TopExp.FirstVertex_s(edge), TopExp.LastVertex_s(edge))
            ]
            a, b = sorted((round(sign * p.X(), 3), round(-sign * p.Y(), 3)) for p in ends)
            if a != b:
                segments.add((a, b))
            edges.Next()
    if not segments:
        raise ValueError("empty projected assembly")
    x, y = zip(*(v for segment in segments for v in segment), strict=True)
    left, top = min(x), min(y)
    scale = min(632 / (max(x) - left), 458 / (max(y) - top))
    dx, dy = center - scale * (left + max(x)) / 2, 340 - scale * (top + max(y)) / 2
    paths = [f'<path d="M{a:g} {b:g}L{c:g} {d:g}"/>' for (a, b), (c, d) in sorted(segments)]
    return f'<g transform="translate({dx} {dy}) scale({scale})" fill="none" stroke="rgb({",".join(map(str, color))})" stroke-width="{1.18 / scale}" stroke-linecap="round">{"".join(paths)}</g>'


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
    <text x="1406" y="50">M4 × {spec.bolt_mm} mm   /   4 module joints</text>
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

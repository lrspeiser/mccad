"""Check a line through a STEP file in its native coordinates, in mm."""

import argparse
import itertools
import json
from pathlib import Path

import cadquery as cq
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_IN


def section(path, origin, direction, length):
    """Solid intervals along a finite line, measured from its start."""
    line = gp_Lin(gp_Pnt(*origin), gp_Dir(*direction))
    res = []
    for solid in cq.importers.importStep(str(path)).solids().vals():
        hits = IntCurvesFace_ShapeIntersector()
        hits.Load(solid.wrapped, 1e-7)
        hits.Perform(line, 0, length)
        if not hits.IsDone():
            raise ValueError("Section failed")
        ts = sorted(
            {
                0.0,
                float(length),
                *(round(hits.WParameter(i), 7) for i in range(1, hits.NbPnt() + 1)),
            }
        )
        checker = BRepClass3d_SolidClassifier(solid.wrapped)
        for a, b in itertools.pairwise(ts):
            if b - a < 1e-6:
                continue
            midpoint = cq.Vector(*origin) + cq.Vector(line.Direction().XYZ().Coord()) * (
                (a + b) * 0.5
            )
            checker.Perform(midpoint.toPnt(), 1e-7)
            if checker.State() == TopAbs_IN:
                res.append({"start": a, "end": b, "thickness": round(b - a, 7)})
    return res


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--origin", nargs=3, type=float, required=True)
    parser.add_argument("--direction", nargs=3, type=float, required=True)
    parser.add_argument("--length", type=float, required=True)
    args = parser.parse_args()
    print(json.dumps(section(args.file, args.origin, args.direction, args.length), indent=2))

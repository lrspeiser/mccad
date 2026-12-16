"""Find local discrepancies on aligned STEP parts, at true scale."""

import json
from pathlib import Path

import cadquery as cq
import numpy as np
from measure import extents, load, place, read
from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
from vtkmodules.vtkCommonCore import reference, vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData, vtkStaticCellLocator


def mesh(shape, coarse=False):
    verts, tris = shape.tessellate(0.0012, 0.14) if coarse else shape.tessellate(0.00035, 0.06)
    V = np.array([v.toTuple() for v in verts])
    F = np.asarray(tris, dtype=np.int64)
    a, b, c = V[F].transpose(1, 0, 2)
    F = F[np.linalg.norm(np.cross(b - a, c - a), axis=1) > 1e-10]
    obj = vtkPolyData()
    pts = vtkPoints()
    pts.SetData(numpy_to_vtk(V, deep=True))
    obj.SetPoints(pts)
    cells = vtkCellArray()
    cells.SetData(3, numpy_to_vtkIdTypeArray(F.flatten(), deep=True))
    obj.SetPolys(cells)
    obj.BuildCells()
    fn = vtkStaticCellLocator()
    fn.SetDataSet(obj)
    fn.BuildLocator()
    return V, F, fn


def mismatch(shape, other, m, other_m, limit=10):
    v, f, _ = m
    q = np.concatenate([v, v[f].mean(axis=1)])
    closest = [0.0, 0.0, 0.0]
    cell = reference(0)
    sub = reference(0)
    d2 = reference(0.0)

    def distance(pt):
        other_m[2].FindClosestPoint(pt, closest, cell, sub, d2)
        return float(d2)

    dist = np.array([distance(pt) for pt in q])
    ids = np.argsort(-dist)[:100]
    used = []
    best = 0
    loc = None
    for i in ids:
        pt = q[i]
        if any(np.linalg.norm(pt - x) < 0.1 for x in used):
            continue
        used.append(pt)
        vertex = cq.Vertex.makeVertex(*pt)
        # Measure to faces, even for interior points. Discard mesh interpolation error.
        ds = shape.Shells()
        start = cq.Compound.makeCompound(ds).distance(vertex)
        end = cq.Compound.makeCompound(other.Shells()).distance(vertex)
        if end - start > best:
            best = end - start
            loc = pt.round(4).tolist()
        if len(used) >= limit:
            break
    return {"gap": round(best, 5), "point": loc, "samples": len(q)}


def check(c):
    if not any(
        (c / arm / "geometry.json").exists() and not (c / arm / "surface.json").exists()
        for arm in ("stock", "outpace")
    ):
        return
    root = Path("public/task1/cases") / c.name[3:]
    ref = load(root / "gt/gt.step")
    ref = ref.translate(tuple(-np.array(extents(ref)).reshape(2, 3).mean(axis=0)))
    rm = mesh(ref)
    for arm in ("stock", "outpace"):
        p = c / arm
        if not (p / "geometry.json").exists() or (p / "surface.json").exists():
            continue
        cand = load(p / "evaluation/model.step")
        R = np.array(read(p / "geometry.json")["rot"])
        T = np.eye(4)
        T[:3, :3] = R
        T[:3, 3] = -R @ np.array(extents(cand)).reshape(2, 3).mean(axis=0)
        cand = place(cand, T)
        cm = mesh(cand)
        results = [mismatch(ref, cand, rm, cm), mismatch(cand, ref, cm, rm)]
        print(p, results, flush=True)
        (p / "surface.json").write_text(json.dumps(results))


if __name__ == "__main__":
    import sys

    for c in sorted(Path("runs").glob("T1-*")):
        if sys.argv[1:] and c.name not in sys.argv[1:]:
            continue
        check(c)

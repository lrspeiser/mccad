"""Replay in-plane service cases from a single sheet STEP and a hash-bound load definition."""

import json
import sys
from copy import deepcopy
from math import pi
from pathlib import Path

import gmsh
import numpy as np
import skfem as fem
from scipy.sparse.linalg import splu
from skfem.models.elasticity import linear_elasticity

from .packages import save, sha
from .topology import BORE, Transfer


def surface(path, case, size, circle):
    gmsh.initialize([], readConfigFiles=False)
    try:
        for key, value in {
            "General.Terminal": 0,
            "General.NumThreads": 1,
            "Mesh.MeshSizeMax": size,
            "Mesh.MeshSizeMin": 0.2,
            "Mesh.MinimumCirclePoints": circle,
            "Mesh.MeshSizeFromCurvature": circle,
        }.items():
            gmsh.option.setNumber(key, value)
        model = gmsh.model
        model.add("sheet")
        model.occ.importShapes(str(path))
        model.occ.synchronize()
        volumes = model.getEntities(3)
        p = case["parameters"]
        t = p["thickness_mm"]
        if len(volumes) != 1 or not np.isclose(
            model.occ.getMass(*volumes[0]), p["area_mm2"] * t, rtol=1e-7
        ):
            raise ValueError("wrong STEP volume")
        faces = model.getEntities(2)
        top = [
            (dim, tag)
            for dim, tag in faces
            if np.isclose(model.occ.getMass(dim, tag), p["area_mm2"], rtol=1e-7)
            and np.allclose(model.getBoundingBox(dim, tag)[2::3], [t, t], atol=1e-6, rtol=0)
        ]
        if len(top) != 1:
            raise ValueError("missing unique top surface")
        model.occ.remove(volumes)
        model.occ.remove([f for f in faces if f != top[0]])
        model.occ.synchronize()
        model.mesh.generate(2)
        types, _, ids = model.mesh.getElements(*top[0])
        tags, coords, _ = model.mesh.getNodes()
        if list(types) != [2]:
            raise ValueError("triangle mesh required")
        used, local = np.unique(ids[0], return_inverse=True)
        order = np.argsort(tags)
        xyz = coords.reshape(-1, 3)[order[np.searchsorted(tags[order], used)]]
        if not np.allclose(xyz[:, 2], t, atol=1e-6, rtol=0):
            raise ValueError("not a planar sheet")
        return fem.MeshTri(
            np.ascontiguousarray(xyz[:, :2].T), np.ascontiguousarray(local.reshape(-1, 3).T)
        )
    finally:
        gmsh.finalize()


def hole(mesh, point):
    boundary = mesh.boundary_facets()
    radial = np.linalg.norm(mesh.p - np.array(point.xy)[:, None], axis=0)
    facets = boundary[np.all(np.abs(radial[mesh.facets[:, boundary]] - BORE) < 1e-5, axis=0)]
    if not len(facets):
        raise ValueError("missing bore for external interface")
    return facets


@fem.LinearForm
def component_x(v, w):
    return v[0]


@fem.LinearForm
def component_y(v, w):
    return v[1]


def solve(root, case, size, circle, store=False):
    task = Transfer.model_validate(case["requirement"])
    p = case["parameters"]
    mesh = surface(root / "part-web.step", case, size, circle)
    element = fem.ElementVector(fem.ElementTriP2())
    basis = fem.Basis(mesh, element)
    if basis.N > 150000 or not np.isclose(basis.dx.sum(), p["area_mm2"], rtol=0.001):
        raise ValueError("invalid mesh size or sectional area")
    e, nu = case["young_mpa"], case["nu"]
    lam = e * nu / (1 - nu**2)
    mu = e / (2 * (1 + nu))
    k = linear_elasticity(lam, mu).assemble(basis) * p["thickness_mm"]
    fixed = basis.get_dofs(facets=np.concatenate([hole(mesh, a) for a in task.anchors])).all()
    free = np.setdiff1d(np.arange(basis.N), fixed)
    factor = splu(k[free, :][:, free].tocsc())
    ix, iy = basis.split_indices()
    if not np.allclose(basis.doflocs[:, ix], basis.doflocs[:, iy]):
        raise ArithmeticError("vector dof mismatch")
    x, y = basis.doflocs[:, ix]
    nodes = [np.isin(ix, basis.get_dofs(facets=hole(mesh, a)).all()) for a in task.anchors]
    fields = {"xy": mesh.p.T, "triangles": mesh.t.T}
    results = []
    for index, load in enumerate(task.loads):
        facets = hole(mesh, load)
        bore = fem.FacetBasis(mesh, element, facets=facets)
        length = bore.dx.sum()
        if not np.isclose(length, 2 * pi * BORE, rtol=0.005):
            raise ValueError("load bore circumference mismatch")
        force = (
            load.fx_n * component_x.assemble(bore) + load.fy_n * component_y.assemble(bore)
        ) / length
        u = np.zeros(basis.N)
        u[free] = factor.solve(force[free])
        reaction = k @ u - force
        reaction[free] = 0
        rest = reaction + force
        scale = np.hypot(load.fx_n, load.fy_n)
        imbalance = np.hypot(rest[ix].sum(), rest[iy].sum()) / scale
        moment_error = abs(x @ rest[iy] - y @ rest[ix]) / (
            scale * max(task.width_mm, task.height_mm)
        )
        dofs = basis.get_dofs(facets=facets).all()
        at_load = np.isin(ix, dofs)
        motion = np.hypot(u[ix], u[iy])[at_load].max()
        grad = basis.interpolate(u).grad
        trace = grad[0, 0] + grad[1, 1]
        sx = 2 * mu * grad[0, 0] + lam * trace
        sy = 2 * mu * grad[1, 1] + lam * trace
        tau = mu * (grad[0, 1] + grad[1, 0])
        vm = np.sqrt(sx * sx - sx * sy + sy * sy + 3 * tau * tau)
        if not (
            imbalance < 1e-6
            and moment_error < 1e-6
            and np.isfinite(vm).all()
            and np.isfinite(motion)
            and motion > 0
        ):
            raise ArithmeticError("unbalanced or invalid solution")
        # Radius of the largest Mohr circle, including the zero out-of-plane principal stress.
        center = (sx + sy) / 2
        radius = np.hypot((sx - sy) / 2, tau)
        shear = (np.maximum(center + radius, 0) - np.minimum(center - radius, 0)) / 2
        fields[f"max_shear_mpa_{index}"] = shear.max(axis=1)
        fields[f"vm_mpa_{index}"] = vm.max(axis=1)
        fields[f"u_mm_{index}"] = u[basis.nodal_dofs].T
        results.append(
            {
                "at_mm": load.xy,
                "load_n": [load.fx_n, load.fy_n],
                "motion_mm": float(motion),
                "peak_xy_shear_mpa": float(np.abs(tau).max()),
                "peak_max_shear_mpa": float(shear.max()),
                "anchors": [
                    {
                        "center_mm": a.xy,
                        "reaction_n": [
                            float(reaction[ix[mask]].sum()),
                            float(reaction[iy[mask]].sum()),
                        ],
                        "local_moment_nmm": float(
                            (x[mask] - a.x_mm) @ reaction[iy[mask]]
                            - (y[mask] - a.y_mm) @ reaction[ix[mask]]
                        ),
                    }
                    for a, mask in zip(task.anchors, nodes, strict=True)
                ],
                "peak_mpa": float(vm.max()),
                "force_imbalance": float(imbalance),
                "moment_imbalance": float(moment_error),
                "support_n": [float(reaction[ix].sum()), float(reaction[iy].sum())],
            }
        )
    if store:
        np.savez_compressed(root / "field.npz", **fields)
    return {
        "target_size_mm": size,
        "circle_segments": circle,
        "dofs": int(basis.N),
        "triangles": int(mesh.nelements),
        "mesh_area_mm2": float(basis.dx.sum()),
        "cases": results,
    }


def simulate(root):
    case = json.loads((root / "load.json").read_bytes())
    if case.get("version") != "transfer.v1" or case["step_sha256"] != sha(root / "part-web.step"):
        raise ValueError("load definition does not match STEP")
    result = {
        "coarse": solve(root, case, 3.2, 24),
        "fine": solve(root, case, 1.8, 40, True),
        "gmsh": gmsh.__version__,
        "skfem": fem.__version__,
        "input_hash": sha(root / "load.json"),
    }
    task = Transfer.model_validate(case["requirement"])
    if task.joint_limits.check_anchor_loss:
        if len(task.anchors) < 3:
            raise ValueError("too few anchors for a removal analysis")
        result["missing_anchors"] = []
        for i in range(len(task.anchors)):
            # Only release the support boundary condition. Keep the actual hole
            # and every original plate feature, including the local stress raiser.
            released = deepcopy(case)
            released["requirement"]["anchors"].pop(i)
            result["missing_anchors"].append(
                {
                    "missing": f"screw_{i}",
                    "coarse": solve(root, released, 3.2, 24),
                    "fine": solve(root, released, 1.8, 40),
                }
            )
    save(root, "plane.json", result)
    return result


if __name__ == "__main__":
    print(json.dumps(simulate(Path(sys.argv[1]))["fine"]["cases"]))

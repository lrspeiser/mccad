"""Couple two independently meshed STEP plates at the mean translations of their bores."""

import json
import sys
from math import hypot, pi
from pathlib import Path

import gmsh
import numpy as np
import skfem as fem
from scipy.sparse import block_diag, bmat, csr_matrix
from scipy.sparse.linalg import splu
from skfem.models.elasticity import linear_elasticity

from .packages import save, sha
from .plane import component_x, component_y, surface
from .splice import RIVETS, STOCK, Splice
from .topology import NU, E


def constrain(basis, facets, origin):
    """A chord mesh's centroid need not fall on the designed bore axis.
    Reproduce translation and rotation exactly, without locking bore rotation.
    """
    indices = basis.split_indices()
    trace = fem.FacetBasis(basis.mesh, basis.elem, facets=facets)
    weights = component_x.assemble(trace)[indices[0]] / trace.dx.sum()
    active = np.flatnonzero(weights)
    offset = basis.doflocs[:, indices[0][active]] - np.asarray(origin)[:, None]
    a = np.vstack([np.ones(len(active)), offset])
    target = np.array([1, 0, 0])
    # For a straight edge one moment equation is redundant.
    corrected = weights[active] + np.linalg.lstsq(a, target - a @ weights[active], rcond=None)[0]
    if np.linalg.norm(a @ corrected - target) > 1e-9 or corrected.min() < -1e-7:
        raise ArithmeticError("unbalanced bore interpolation")
    result = np.zeros((2, basis.N))
    for k, ids in enumerate(indices):
        result[k, ids[active]] = corrected
    return result


def build(root, key, spec, p, size, circle):
    top = key == "upper"
    t = spec.upper_mm if top else p["lower_mm"]
    shift = 0 if top else spec.span_mm - p["length_mm"]
    mesh = surface(
        root / f"part-{key}.step",
        {"parameters": {"area_mm2": p["area_mm2"], "thickness_mm": t}},
        size,
        circle,
    )
    basis = fem.Basis(mesh, fem.ElementVector(fem.ElementTriP2()))
    if basis.N > 145000 or not np.isclose(basis.dx.sum(), p["area_mm2"], rtol=0.001):
        raise ValueError("unexpected mesh")
    b = mesh.boundary_facets()
    edge = b[
        np.all(np.abs(mesh.p[0, mesh.facets[:, b]] - (0 if top else p["length_mm"])) < 1e-6, axis=0)
    ]
    end = fem.FacetBasis(mesh, basis.elem, facets=edge)
    if not np.isclose(end.dx.sum(), spec.width_mm):
        raise ValueError("missing loaded or fixed edge")
    rows = []
    for x, y in p["holes_mm"]:
        center = [x - shift, y]
        radial = np.linalg.norm(mesh.p - np.array(center)[:, None], axis=0)
        facets = b[np.all(np.abs(radial[mesh.facets[:, b]] - p["diameter_mm"] / 2) < 1e-5, axis=0)]
        if not len(facets):
            raise ValueError("missing fastener bore")
        trace = fem.FacetBasis(mesh, basis.elem, facets=facets)
        if not np.isclose(trace.dx.sum(), pi * p["diameter_mm"], rtol=0.005):
            raise ValueError("bore circumference")
        rows.append(constrain(basis, facets, center))
    lam = E * NU / (1 - NU**2)
    mu = E / (2 * (1 + NU))
    k = linear_elasticity(lam, mu).assemble(basis) * t
    dofs = basis.get_dofs(facets=edge).all()
    forces = np.zeros((basis.N, len(spec.loads)))
    if top:
        for i, f in enumerate(spec.loads):
            forces[:, i] = (
                f.fx_n * component_x.assemble(end) + f.fy_n * component_y.assemble(end)
            ) / end.dx.sum()
    return basis, k, np.vstack(rows), dofs, forces


def stresses(basis, u):
    grad = basis.interpolate(u).grad
    ex, ey = grad[0, 0], grad[1, 1]
    xx = E / (1 - NU**2) * (ex + NU * ey)
    yy = E / (1 - NU**2) * (ey + NU * ex)
    xy = E / (2 * (1 + NU)) * (grad[0, 1] + grad[1, 0])
    return np.sqrt(xx * xx + yy * yy - xx * yy + 3 * xy * xy).max(axis=1)


def solve(root, spec, p, size, circle, store):
    upper, ku, cu, ends, fu = build(root, "upper", spec, p, size, circle)
    lower, kl, cl, fixed, fl = build(root, "lower", spec, p, size, circle)
    k = block_diag([ku, kl], format="csc")
    free = np.setdiff1d(np.arange(k.shape[0]), upper.N + fixed)
    small = k[free, :][:, free]
    forces = np.vstack([fu, fl])
    # The multiplier of each pair is a force. Scale its column for numerical conditioning.
    scale = E
    links = csr_matrix(np.hstack([cu, -cl]))
    points = np.array(p["holes_mm"])
    count = len(points)
    records = []
    fields = {}
    for key, basis in (("upper", upper), ("lower", lower)):
        fields[key + "_xy"] = basis.mesh.p.T
        fields[key + "_triangles"] = basis.mesh.t.T
    for removed in range(-1, count if spec.check_rivet_loss else 0):
        active = np.flatnonzero(np.arange(count) != removed)
        constraints = links[np.ravel([[2 * i, 2 * i + 1] for i in active])]
        c = constraints[:, free] * scale
        matrix = bmat([[small, c.T], [c, None]], format="csc")
        rhs = np.vstack([forces[free], np.zeros((c.shape[0], forces.shape[1]))])
        solution = splu(matrix).solve(rhs)
        for i, f in enumerate(spec.loads):
            u = np.zeros(k.shape[0])
            u[free] = solution[: len(free), i]
            pins = -solution[len(free) :, i].reshape(-1, 2) * scale
            if not np.all(np.isfinite(solution)):
                raise ArithmeticError("invalid elastic solution")
            residual = k @ u - forces[:, i] - constraints.T @ pins.ravel()
            applied = np.array([f.fx_n, f.fy_n])
            norm = hypot(*applied)
            fixed_residual = residual[upper.N :]
            ix, iy = lower.split_indices()
            support = np.array([fixed_residual[ix].sum(), fixed_residual[iy].sum()])
            moment = (
                points[active, 0] @ pins[:, 1]
                - points[active, 1] @ pins[:, 0]
                - spec.width_mm / 2 * f.fx_n
            )
            x, y = lower.doflocs[:, ix]
            external = (
                (x + spec.span_mm - p["length_mm"]) @ fixed_residual[iy]
                - y @ fixed_residual[ix]
                - spec.width_mm / 2 * f.fx_n
            )
            work = forces[:, i] @ u
            errors = {
                "free_force": float(np.linalg.norm(residual[free]) / norm),
                "upper_force": float(np.linalg.norm(pins.sum(axis=0) + applied) / norm),
                "whole_force": float(np.linalg.norm(support + applied) / norm),
                "upper_moment": float(abs(moment) / (norm * spec.span_mm)),
                "whole_moment": float(abs(external) / (norm * spec.span_mm)),
                "work": float(abs(work - u @ (k @ u)) / max(abs(work), 1e-12)),
                "constraint_mm": float(np.max(np.abs(constraints @ u))),
            }
            if work <= 0 or max(errors.values()) > 1e-6:
                raise ArithmeticError(f"elastic equilibrium mismatch {errors}")
            ix, iy = upper.split_indices()
            motion = np.hypot(u[ix], u[iy])[np.isin(ix, ends)].max()
            vm = 0
            for key, basis, v in (("upper", upper, u[: upper.N]), ("lower", lower, u[upper.N :])):
                values = stresses(basis, v)
                vm = max(vm, float(values.max()))
                if store:
                    label = f"{key}_{i}_{removed}"
                    fields[label + "_vm_mpa"] = values
                    fields[label + "_u_mm"] = v[basis.nodal_dofs].T
            reactions = {f"pin_{j}": r.tolist() for j, r in zip(active, pins, strict=True)}
            records.append(
                {
                    "load_index": i,
                    "removed": int(removed),
                    "applied_n": applied.tolist(),
                    "upper_pin_reactions_n": reactions,
                    "support_n": support.tolist(),
                    "peak_pin_n": float(np.linalg.norm(pins, axis=1).max()),
                    "motion_mm": float(motion),
                    "peak_vm_mpa": vm,
                    "strain_energy_nmm": float(work / 2),
                    "errors": errors,
                }
            )
    if store:
        np.savez_compressed(root / "fields.npz", **fields)
    return {
        "dofs": int(k.shape[0]),
        "triangles": int(upper.mesh.nelements + lower.mesh.nelements),
        "size_mm": size,
        "circle_segments": circle,
        "cases": records,
    }


def simulate(root):
    case = json.loads((root / "splice.json").read_text())
    if case["version"] != "splice.v1":
        raise ValueError("unexpected case")
    for key in ["upper", "lower"]:
        name = f"part-{key}.step"
        if sha(root / name) != case["sha256"][name]:
            raise ValueError("changed plate STEP")
    spec = Splice.model_validate(case["requirement"])
    p = case["design"]
    if (
        p["lower_mm"] != STOCK[p["sheet_sku"]].thickness_mm
        or p["diameter_mm"] != RIVETS[p["rivet"]].drill_mm
    ):
        raise ValueError("catalog mismatch")
    a = solve(root, spec, p, 4.8, 20, False)
    b = solve(root, spec, p, 3.2, 32, True)
    pairs = list(zip(a["cases"], b["cases"], strict=True))
    for left, right in pairs:
        if (left["load_index"], left["removed"]) != (right["load_index"], right["removed"]):
            raise ValueError("case mismatch")

    def delta(metric):
        return max(abs(row[metric] / ref[metric] - 1) for row, ref in pairs)

    rows = a["cases"] + b["cases"]
    peak = max(rows, key=lambda r: r["peak_pin_n"])
    report = {
        "case_sha256": sha(root / "splice.json"),
        "coarse": a,
        "fine": b,
        "gmsh": gmsh.__version__,
        "skfem": fem.__version__,
        "peak_pin_n": peak["peak_pin_n"],
        "worst_case": {"load_index": peak["load_index"], "removed": peak["removed"]},
        "peak_vm_mpa": max(r["peak_vm_mpa"] for r in rows),
        "max_motion_mm": max(r["motion_mm"] for r in rows),
        "motion_change": delta("motion_mm"),
        "peak_change": delta("peak_pin_n"),
        "E_mpa": E,
        "poisson_ratio": NU,
    }
    save(root, "elastic.json", report)
    return report


if __name__ == "__main__":
    result = simulate(Path(sys.argv[1]))
    print(json.dumps({k: v for k, v in result.items() if k not in ("coarse", "fine")}))

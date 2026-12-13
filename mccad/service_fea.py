"""Thin panel bending and membrane action coupled to rigid mounted bodies, in mm, N."""

import json
import sys
from math import pi
from pathlib import Path

import numpy as np
import skfem as fem
from scipy.sparse import block_diag, bmat, csr_matrix
from scipy.sparse.linalg import splu
from skfem.helpers import dd, ddot, trace
from skfem.models.elasticity import linear_elasticity

from .packages import save, sha
from .plane import surface
from .service import Service, prepare_case

G = 9.80665


def bending(mesh, e, nu, t):
    @fem.BilinearForm
    def form(u, v, w):
        return (1 - nu) * ddot(dd(u), dd(v)) + nu * trace(dd(u)) * trace(dd(v))

    basis = fem.Basis(mesh, fem.ElementTriMorley())
    return basis, form.assemble(basis) * (e * t**3 / (12 * (1 - nu**2)))


def bore(mesh, axis):
    """Lumped edge integration corrected to reproduce rigid translations and rotations."""
    edges = mesh.facets[:, mesh.boundary_facets()]
    center = np.asarray(axis["xy"])[:, None]
    d = axis["diameter_mm"]
    radial = np.linalg.norm(mesh.p - center, axis=0)
    edge = edges[:, np.all(np.abs(radial[edges] - d / 2) < 1e-5, axis=0)]
    lengths = np.linalg.norm(mesh.p[:, edge[0]] - mesh.p[:, edge[1]], axis=0)
    if abs(lengths.sum() / (pi * d) - 1) > 0.006:
        raise ValueError("missing or distorted service bore")
    ix = np.unique(edge)
    weights = np.bincount(edge.ravel(), weights=np.tile(lengths, 2))[ix] / (2 * lengths.sum())
    a = np.vstack((np.ones(len(ix)), mesh.p[:, ix] - center))
    target = np.array([1.0, 0.0, 0.0])
    weights += np.linalg.lstsq(a, target - a @ weights, rcond=None)[0]
    if min(weights) < 0 or np.linalg.norm(a @ weights - target) > 1e-9:
        raise ArithmeticError("invalid force centroid")
    return ix, weights


def cross(r):
    x, y, z = r
    return np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])


def gravity(mesh):
    # Lump the self-weight at vertices. The sum and both first moments are exact
    # on the polygonal mesh including its cutouts.
    basis = fem.Basis(mesh, fem.ElementTriP1())
    return np.bincount(mesh.t.ravel(), weights=np.tile(basis.dx.sum(axis=1), 3)) / (
        3 * basis.dx.sum()
    )


def system(mesh, case, duty):
    t = case["parameters"]["thickness_mm"]
    material = duty.materials[case["sheet"]["material"]]
    e, nu = material.young_mpa, material.poisson
    mem = fem.Basis(mesh, fem.ElementVector(fem.ElementTriP1()))
    flat = linear_elasticity(e * nu / (1 - nu**2), e / (2 * (1 + nu))).assemble(mem) * t
    flex, kb = bending(mesh, e, nu, t)
    n = mem.N + flex.N
    keys = list(case["bodies"])
    span = max(case["width_mm"], case["depth_mm"])
    body = {key: n + 6 * i for i, key in enumerate(keys)}
    N = n + 6 * len(keys)
    stiffness = block_diag([flat, kb, csr_matrix((N - n, N - n))], format="csc")
    nodes = np.vstack([mem.nodal_dofs, mem.N + flex.nodal_dofs])
    rows, cols, vals = [], [], []
    for i, ax in enumerate(case["axes"]):
        idx, w = bore(mesh, ax)
        for j in range(3):
            rows.extend([3 * i + j] * len(idx))
            cols.extend(nodes[j, idx])
            vals.extend(w)
        key = ax["group"]
        if key == "frame":
            continue
        r = np.array([*ax["xy"], t / 2]) - case["bodies"][key]["center_mm"]
        # Plate displacement minus the rigid motion at each fastener axis.
        mat = np.hstack([-np.eye(3), cross(r) / span])
        for j, k in zip(*np.nonzero(mat), strict=True):
            rows.append(i * 3 + j)
            cols.append(body[key] + k)
            vals.append(mat[j, k])
    C = csr_matrix((vals, (rows, cols)), shape=(3 * len(case["axes"]), N))
    f = np.zeros((N, len(duty.loads)))
    weights = gravity(mesh)
    control = weights @ mesh.p.T
    if np.linalg.norm(control - case["panel"]["center_mm"][:2]) > 0.02:
        raise ArithmeticError("plate mass centroid mismatch")
    loads = []
    for i, load in enumerate(duty.loads):
        g = np.array(load.effective_g) * G / 1000
        force = g * case["panel"]["mass_g"]
        f[nodes, i] = force[:, None] * weights
        applied = [(np.array([*control, t / 2]), force)]
        for key, entry in case["bodies"].items():
            j = body[key]
            cg = np.array(entry["center_mm"])
            inertial = g * entry["mass_g"]
            f[j : j + 3, i] = inertial
            applied.append((cg, inertial))
            for point in load.forces:
                if point.device == key:
                    f[j : j + 3, i] += point.force_n
                    f[j + 3 : j + 6, i] += np.cross(point.offset_mm, point.force_n) / span
                    applied.append((cg + point.offset_mm, np.asarray(point.force_n)))
        loads.append(applied)
    return stiffness, C, f, nodes, mem, flex, body, loads, span


def states(k, c, f, missing, scale):
    """For each loss enforce zero reaction by freeing the three corresponding constraint rows.

    The 3x3 correction is obtained from the intact system's inverse action. This is an
    exact linear elimination, tested against independent refactorization after row removal.
    """
    N = k.shape[0]
    a = bmat([[k, c.T * scale], [c * scale, None]], format="csc")
    lu = splu(a)
    base = lu.solve(np.vstack([f, np.zeros((c.shape[0], f.shape[1]))]))
    for index in [-1, *missing]:
        x = base
        if index >= 0:
            rows = N + 3 * index + np.arange(3)
            rhs = np.zeros((a.shape[0], 3))
            rhs[rows, np.arange(3)] = 1
            corrections = lu.solve(rhs)
            x = base - corrections @ np.linalg.solve(corrections[rows], base[rows])
        if not np.isfinite(x).all():
            raise ArithmeticError("nonfinite response")
        yield index, x[:N], x[N:] * scale


def stresses(mem, flex, u, t, material):
    """Kirchhoff top and bottom fiber stresses. Return envelope per triangle."""
    gradient = mem.interpolate(u[: mem.N]).grad[:, :, :, 0]
    curvature = flex.interpolate(u[mem.N : mem.N + flex.N]).hess[:, :, :, 0]
    e, nu = material.young_mpa, material.poisson
    vm = 0
    for z in (-t / 2, t / 2):
        strain = (gradient + gradient.swapaxes(0, 1)) * 0.5 - z * curvature
        xx, yy = strain[0, 0], strain[1, 1]
        sx = e / (1 - nu**2) * (xx + nu * yy)
        sy = e / (1 - nu**2) * (yy + nu * xx)
        tau = e / (1 + nu) * strain[0, 1]
        vm = np.maximum(vm, np.sqrt(sx * sx + sy * sy - sx * sy + 3 * tau * tau))
    return vm


def audit(k, c, u, f, pins, released, applied, span, case, body, t):
    active = np.ones(len(pins), dtype=bool)
    if released >= 0:
        active[released] = False
    frame = np.array([a["group"] == "frame" for a in case["axes"]])
    norm = max(1e-8, sum(np.linalg.norm(v) for _, v in applied))
    loads = applied + [
        (np.array([*a["xy"], t / 2]), -v)
        for a, v, b in zip(case["axes"], pins, frame, strict=True)
        if b
    ]
    work = f @ u
    power = k @ u
    errors = {
        "unbalanced": np.linalg.norm(power + c.T @ pins.ravel() - f) / norm,
        "constraint_mm": np.max(np.abs((c @ u).reshape(-1, 3)[active])),
        "released": np.linalg.norm(pins[released]) / norm if released >= 0 else 0.0,
        "force": np.linalg.norm(sum(v for _, v in loads)) / norm,
        "moment": np.linalg.norm(sum(np.cross(x, v) for x, v in loads)) / (span * norm),
        "work": abs(work - power @ u) / max(abs(work), 1e-10),
    }
    for key, j in body.items():
        cg = case["bodies"][key]["center_mm"]
        residual = f[j : j + 6].copy()
        for a, v in zip(case["axes"], pins, strict=True):
            if a["group"] == key:
                residual[:3] += v
                residual[3:] += np.cross(np.array([*a["xy"], t / 2]) - cg, v) / span
        errors[key + "_balance"] = np.linalg.norm(residual) / norm
    if work < -1e-10 or max(errors.values()) > 2e-5:
        raise ArithmeticError(f"unbalanced panel {errors}")
    return errors


def solve(root, case, duty, size, circle, store=False):
    mesh = surface(root / "part-plate.step", case, size, circle)
    if mesh.nvertices > 40000 or not np.isclose(mesh.p.shape[0], 2):
        raise ValueError("unsupported panel mesh")
    approx = fem.Basis(mesh, fem.ElementTriP1()).dx.sum()
    if not np.isclose(approx, case["parameters"]["area_mm2"], rtol=0.001):
        raise ValueError("panel area mismatch")
    k, c, forces, nodes, mem, flex, body, loads, span = system(mesh, case, duty)
    t = case["parameters"]["thickness_mm"]
    material = duty.materials[case["sheet"]["material"]]
    axes = case["axes"]
    fields = {"xy": mesh.p.T, "triangles": mesh.t.T}
    missing = [i for i, a in enumerate(axes) if duty.release(a["group"])]
    records = []
    for removed, displ, multipliers in states(k, c, forces, missing, material.young_mpa * t):
        for i, load in enumerate(duty.loads):
            u = displ[:, i]
            p = multipliers[:, i].reshape(-1, 3)
            errors = audit(k, c, u, forces[:, i], p, removed, loads[i], span, case, body, t)
            stress = stresses(mem, flex, u, t, material)
            disp = u[nodes].T
            if store:
                key = f"case_{len(records)}"
                fields[key + "_xyz_mm"] = disp.astype(np.float32)
                fields[key + "_vm_mpa"] = stress.astype(np.float32)
            records.append(
                {
                    "load": load.name,
                    "released": axes[removed]["id"] if removed >= 0 else None,
                    "bend_mm": float(np.max(np.abs(disp[:, 2]))),
                    "motion_mm": max(float(np.linalg.norm(u[j : j + 3])) for j in body.values()),
                    "stress_mpa": float(stress.max()),
                    "bodies": {
                        key: {
                            "translation_mm": u[j : j + 3].tolist(),
                            "rotation_rad": (u[j + 3 : j + 6] / span).tolist(),
                        }
                        for key, j in body.items()
                    },
                    "reactions_n": {
                        a["id"]: (-v if a["group"] == "frame" else v).tolist()
                        for index, (a, v) in enumerate(zip(axes, p, strict=True))
                        if index != removed
                    },
                    "strain_energy_nmm": float((u @ forces[:, i]) / 2),
                    "errors": errors,
                }
            )
    kept = []
    if store:
        kept = (
            list(range(len(records)))
            if duty.save_all_fields
            else sorted(
                set(range(len(duty.loads)))
                | {
                    max(range(len(records)), key=lambda i, k=metric: records[i][k])
                    for metric in ("bend_mm", "motion_mm", "stress_mpa")
                }
            )
        )
        saved = {
            k: v
            for k, v in fields.items()
            if not k.startswith("case_") or int(k.split("_")[1]) in kept
        }
        np.savez_compressed(root / "service-fields.npz", **saved)
    return {
        "field_cases": kept,
        "size_mm": size,
        "circle_segments": circle,
        "triangles": mesh.nelements,
        "dofs": k.shape[0],
        "cases": records,
    }


def comparison(coarse, fine):
    peaks = {}
    for i, (a, b) in enumerate(zip(coarse["cases"], fine["cases"], strict=True)):
        if (a["load"], a["released"]) != (b["load"], b["released"]) or a["reactions_n"].keys() != b[
            "reactions_n"
        ].keys():
            raise ValueError("inconsistent service cases")
        av, bv = [
            np.asarray([r["reactions_n"][k] for k in sorted(r["reactions_n"])]) for r in (a, b)
        ]
        change = {
            k: abs(a[k] - b[k]) / max(1e-8, abs(b[k]))
            for k in ("bend_mm", "motion_mm", "stress_mpa")
        }
        change["joint_vector_n"] = np.linalg.norm(av - bv, axis=1).max() / max(
            1e-8, np.linalg.norm(bv, axis=1).max()
        )
        for k, v in change.items():
            if k not in peaks or v > peaks[k]["fraction"]:
                peaks[k] = {"fraction": float(v), "case": i}
    return peaks


def simulate(root):
    case = json.loads((root / "service.json").read_text())
    if case.get("version") != "panel_service.v1" or any(
        sha(root / k) != v
        for k, v in case["sha256"].items()
        if k in ("assembly.step", "part-plate.step")
    ):
        raise ValueError("changed service STEP or version")
    duty = Service.model_validate(case["duty"])
    if prepare_case(root, duty) != case:
        raise ValueError("service inputs differ from CAD")
    # Keep a bounded global element count on large equipment plates.
    size = max(3.4, (case["parameters"]["area_mm2"] / 3800) ** 0.5)
    a = solve(root, case, duty, size * 1.7, 18)
    b = solve(root, case, duty, size, 28, True)
    from .service_report import assess

    result = {
        "case_sha256": sha(root / "service.json"),
        "coarse": a,
        "fine": b,
        "mesh_change": comparison(a, b),
    }
    result["summary"] = assess(root, case, duty, result)
    save(root, "response.json", result)
    return result


if __name__ == "__main__":
    print(json.dumps(simulate(Path(sys.argv[1]))["summary"]["governing"]))

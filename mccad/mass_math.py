"""Exact volume integrals and assembly mass moments, in grams and millimetres."""

import cadquery as cq
import numpy as np

G = 9.80665


def solid_moments(shape, density):
    rho = density * 1e-6
    return {
        "mass_g": shape.Volume() * rho,
        "center_mm": list(shape.Center().toTuple()),
        "inertia_g_mm2": (np.array(cq.Shape.matrixOfInertia(shape)) * rho).tolist(),
    }


def assembly_moments(entries):
    mass = sum(e["mass_g"] for e in entries)
    center = sum(e["mass_g"] * np.array(e["center_mm"]) for e in entries) / mass
    tensor = np.zeros((3, 3))
    for e in entries:
        d = e["center_mm"] - center
        tensor += np.array(e["inertia_g_mm2"]) + e["mass_g"] * (
            d.dot(d) * np.eye(3) - np.outer(d, d)
        )
    if not np.isfinite(tensor).all() or np.linalg.eigvalsh(tensor).min() <= 0:
        raise ValueError("invalid inertia tensor")
    return {
        "mass_g": mass,
        "weight_n": mass * G / 1000,
        "center_mm": center.tolist(),
        "inertia_g_mm2": tensor.tolist(),
    }

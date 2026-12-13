"""Bounded layout generator and batched eccentric load calculations, in mm and N."""

from collections import defaultdict
from itertools import product
from math import dist

import numpy as np


def layouts(spec):
    """Place rivets relative to the seam center. Include asymmetric alternatives."""
    rows = defaultdict(list)
    cx, cy = spec.span_mm / 2, spec.width_mm / 2
    for overlap in range(spec.min_overlap_mm, spec.max_overlap_mm + 1, 4):
        x = overlap // 2
        y = spec.width_mm // 2
        for a, b in product(sorted({x - 5, x - 8, x - 11}), sorted({y - 5, y - 8, y - 11, y // 2})):
            if a < 4 or b < 5:
                continue
            corners = [(-a, -b), (-a, b), (a, -b), (a, b)]
            patterns = {
                "triangle": [(-a, -b), (-a, b), (a, 0)],
                "reverse": [(a, -b), (a, b), (-a, 0)],
                "box": corners,
                "diamond": [(-a, 0), (0, b), (a, 0), (0, -b)],
                "five": [*corners, (0, 0)],
                "six": [*corners, (-a, 0), (a, 0)],
            }
            if a == x - 5:
                patterns.update(pair=[(0, b), (0, -b)], line=[(0, b), (0, -b), (0, 0)])
            for name, points in patterns.items():
                if not spec.min_count <= len(points) <= spec.max_count:
                    continue
                if spec.check_rivet_loss and len(points) < 3:
                    continue
                rows[len(points)].append(
                    (name, overlap, [[cx + u, cy + v] for u, v in sorted(points)])
                )
    return rows


def demands(xp, coords, forces, width, loss):
    """All patterns of one size, each independent load and each released pin.
    Equal in-plane stiffness, zero moment at each pin. Return peak force per pattern.
    """
    n = coords.shape[1]
    peak = None
    for removed in range(-1, n if loss else 0):
        points = (
            coords
            if removed < 0
            else xp.concatenate([coords[:, :removed, :], coords[:, removed + 1 :, :]], axis=1)
        )
        x = points[:, :, 0]
        y = points[:, :, 1]
        cx = xp.mean(x, axis=1, keepdims=True)
        cy = xp.mean(y, axis=1, keepdims=True)
        dx = x - cx
        dy = y - cy
        polar = xp.sum(dx * dx + dy * dy, axis=1, keepdims=True)
        for load in forces:
            fx, fy = load.fx_n, load.fy_n
            k = (-cx * fy - (width / 2 - cy) * fx) / polar
            rx = k * dy - fx / points.shape[1]
            ry = -k * dx - fy / points.shape[1]
            case = xp.max(rx * rx + ry * ry, axis=1)
            peak = case if peak is None else xp.maximum(peak, case)
    return xp.sqrt(peak)


def batches(spec):
    """The double precision CPU reference decides close calls on every backend."""
    for rows in layouts(spec).values():
        coords = np.asarray([r[2] for r in rows], dtype=np.float64)
        args = (spec.loads, spec.width_mm, spec.check_rivet_loss)
        peak = demands(np, coords, *args)
        if not np.isfinite(peak).all():
            raise ArithmeticError("invalid bolt group")
        if spec.backend == "metal":
            import mlx.core as mx

            if not mx.metal.is_available():
                raise RuntimeError("Metal device unavailable")
            with mx.stream(mx.gpu):
                gpu = np.asarray(demands(mx, mx.array(coords.astype(np.float32)), *args))
            if not np.allclose(gpu, peak, rtol=2e-5, atol=1e-6):
                raise ArithmeticError("Metal force mismatch")
        for (name, overlap, points), p in zip(rows, peak, strict=True):
            spacing = min(dist(a, b) for i, a in enumerate(points) for b in points[i + 1 :])
            edge = min(
                min(
                    x - (spec.span_mm - overlap) / 2,
                    (spec.span_mm + overlap) / 2 - x,
                    y,
                    spec.width_mm - y,
                )
                for x, y in points
            )
            access = min(
                (
                    dist([k.x_mm, k.y_mm], point) - k.radius_mm
                    for k in spec.keepouts
                    for point in points
                ),
                default=5000,
            )
            yield name, overlap, points, float(p), spacing, edge, access

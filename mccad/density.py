"""Explore material distribution on a fixed grid, then extract a connected sheet profile.

The density field is only a proposal. Acceptance always requires fresh meshes from STEP.
"""

from dataclasses import dataclass
from itertools import product
from math import sqrt

import numpy as np
import shapely as sh
from scipy.ndimage import convolve, gaussian_filter1d
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from .study import digest

CELL = 4
PAD = 8
CORE = 3
ITERATIONS = 32


def quad(nu=0.33):
    """Bilinear unit square in plane stress, unit thickness and modulus. 2×2 Gauss rule."""
    corners = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], dtype=float)
    d = np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) / (1 - nu**2)
    k = np.zeros((8, 8))
    for a, b in product([-1 / sqrt(3), 1 / sqrt(3)], repeat=2):
        dx = corners[:, 0] * (1 + corners[:, 1] * b) / 2
        dy = corners[:, 1] * (1 + corners[:, 0] * a) / 2
        gradient = np.zeros((3, 8))
        gradient[0, ::2], gradient[1, 1::2] = dx, dy
        gradient[2, ::2], gradient[2, 1::2] = dy, dx
        k += gradient.T @ d @ gradient / 4
    return k


class Domain:
    def __init__(self, task):
        self.task = task
        nx, ny = task.width_mm // CELL, task.height_mm // CELL
        self.nx, self.ny = nx, ny
        x, y = np.meshgrid(np.arange(nx), np.arange(ny))
        index = (y * (nx + 1) + x).ravel()
        nodes = index[:, None] + np.array([0, 1, nx + 2, nx + 1])
        self.edofs = (2 * nodes[:, :, None] + np.arange(2)).reshape(-1, 8)
        self.row = np.repeat(self.edofs, 8, axis=1).ravel()
        self.col = np.tile(self.edofs, (1, 8)).ravel()
        cx, cy = (x + 0.5) * CELL, (y + 0.5) * CELL
        self.void = np.zeros_like(cx, dtype=bool)
        self.pad = np.zeros_like(self.void)
        self.k = quad()
        self.force = np.zeros((2 * (nx + 1) * (ny + 1), len(task.loads)))
        self.disks = [sh.Point(p.xy) for p in task.sites]
        self.reserved = [
            sh.Point(o.xy).buffer(o.radius_mm + task.clearance_mm + 0.65, quad_segs=20)
            for o in task.keepouts
        ]
        self.region = sh.box(0, 0, task.width_mm, task.height_mm).difference(
            sh.union_all(self.reserved)
        )
        self.pads = sh.union_all([p.buffer(PAD, quad_segs=10) for p in self.disks])
        for o in task.keepouts:
            self.void |= np.hypot(cx - o.x_mm, cy - o.y_mm) <= o.radius_mm + task.clearance_mm + 1
        for site in task.sites:
            self.pad |= np.hypot(cx - site.x_mm, cy - site.y_mm) <= PAD

        def dof(p):
            return 2 * (round(p.y_mm / CELL) * (nx + 1) + round(p.x_mm / CELL))

        fixed = [dof(p) + i for p in task.anchors for i in (0, 1)]
        self.free = np.setdiff1d(np.arange(len(self.force)), fixed)
        for i, p in enumerate(task.loads):
            self.force[dof(p) : dof(p) + 2, i] = [p.fx_n, p.fy_n]
        self.design = ~(self.pad | self.void)
        self.allowed = (~self.void).sum()
        xx, yy = np.meshgrid(np.arange(-2, 3), np.arange(-2, 3))
        self.kernel = np.maximum(2.3 - np.hypot(xx, yy), 0)
        self.norm = convolve((~self.void).astype(float), self.kernel, mode="constant")
        self.norm[self.void] = 1

    def run(self, fraction):
        if (
            np.any(self.pad & self.void)
            or not self.design.any()
            or not self.region.covers(self.pads)
        ):
            return None
        target = fraction * self.allowed - self.pad.sum()
        if target <= 0:
            return None
        x = np.full((self.ny, self.nx), target / self.design.sum())
        x[self.pad] = 1
        x[self.void] = 0
        u = np.zeros_like(self.force)
        weights = 1 / np.maximum((self.force**2).sum(axis=0), 1)
        trace = []
        for iteration in range(ITERATIONS + 1):
            penal = 1e-6 + (1 - 1e-6) * x.ravel() ** 3
            matrix = coo_matrix(
                ((penal[:, None] * self.k.ravel()).ravel(), (self.row, self.col)),
                shape=(len(u), len(u)),
            ).tocsc()
            free = self.free
            u[free] = spsolve(matrix[free, :][:, free], self.force[free]).reshape(len(free), -1)
            energy = np.einsum(
                "eic,ij,ejc,c->e", u[self.edofs], self.k, u[self.edofs], weights, optimize=True
            )
            if not np.all(np.isfinite(energy)):
                raise ArithmeticError("invalid density solve")
            if iteration % 2 == 0:
                trace.append(
                    {
                        "iteration": iteration,
                        "objective": float(energy @ penal),
                        "fraction": float(x.sum() / self.allowed),
                        "density_u8": np.rint(x * 255).astype(np.uint8).tobytes().hex(),
                    }
                )
            if iteration == ITERATIONS:
                break
            # Filter sensitivities before a volume-constrained optimality update.
            raw = 3 * (1 - 1e-6) * x**3 * np.maximum(energy.reshape(x.shape), 0)
            grad = convolve(raw, self.kernel, mode="constant") / (self.norm * np.maximum(x, 0.01))
            active = x[self.design]
            gain = active * np.sqrt(np.maximum(grad[self.design], 1e-18))
            lo, hi = 0.0, float(np.max(grad) + 1)
            lower, upper = np.maximum(active - 0.17, 0.002), np.minimum(active + 0.17, 1.0)
            for _ in range(56):
                step = (lo + hi) / 2
                updated = np.clip(gain / np.sqrt(step), lower, upper)
                if updated.sum() > target:
                    lo = step
                else:
                    hi = step
            x[self.design] = updated
        return x, {"cell_mm": CELL, "nx": self.nx, "ny": self.ny, "snapshots": trace}


@dataclass
class Outline:
    loops: list
    area: float
    shape_hash: str
    clearance: float | None


def loop(ring):
    points = [[round(u, 3), round(v, 3)] for u, v in list(ring.coords)[:-1]]
    # Rounding occasionally places a nearly straight point exactly on a segment.
    while len(points) > 2:
        n = len(points)
        for i, b in enumerate(points):
            a, c = points[i - 1], points[(i + 1) % n]
            if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < 1e-9:
                points.pop(i)
                break
        else:
            break
    return points


def soften(ring):
    # Sample along the closed boundary at about 1 mm spacing and filter out grid steps.
    distances = np.linspace(0, ring.length, max(12, round(ring.length)), endpoint=False)
    coords = sh.get_coordinates(sh.line_interpolate_point(ring, distances))
    return gaussian_filter1d(coords, 4, axis=0, mode="wrap")


def outline(domain, field, cutoff):
    """Discard islands, protect fastener seats and require paths after a 3 mm inward offset."""
    y, x = np.where(field >= cutoff)
    tiles = sh.box(x * CELL, y * CELL, (x + 1) * CELL, (y + 1) * CELL)
    raw = sh.coverage_union_all(tiles)
    closed = raw.buffer(3.2, quad_segs=5).buffer(-3.2, quad_segs=5)
    pieces = [
        sh.Polygon(soften(p.exterior), [soften(r) for r in p.interiors if r.length > 30]).buffer(0)
        for p in sh.get_parts(closed)
        if p.area > 32
    ]
    filled = sh.union_all(pieces).union(domain.pads)
    clipped = filled.intersection(domain.region)
    cores = sh.get_parts(clipped.buffer(-CORE - 0.45, quad_segs=6))
    solid = next((p for p in cores if all(p.contains(pt) for pt in domain.disks)), None)
    if solid is None:
        return None
    shape = solid.buffer(CORE + 0.45, quad_segs=6).simplify(0.25)
    if shape.geom_type != "Polygon":
        return None
    loops = [loop(shape.exterior), *(loop(ring) for ring in shape.interiors)]
    if len(loops) > 16 or any(not 3 <= len(r) <= 256 for r in loops):
        return None
    result = sh.Polygon(loops[0], loops[1:])
    if not result.is_valid or result.minimum_clearance < 0.1:
        return None
    if not all(result.covers(p.buffer(PAD - 0.6)) for p in domain.disks):
        return None
    if not any(
        all(core.contains(pt) for pt in domain.disks) for core in sh.get_parts(result.buffer(-CORE))
    ):
        return None
    gaps = [result.distance(sh.Point(ob.xy)) - ob.radius_mm for ob in domain.task.keepouts]
    if gaps and min(gaps) < domain.task.clearance_mm:
        return None
    return Outline(loops, result.area, digest(loops), min(gaps) if gaps else None)

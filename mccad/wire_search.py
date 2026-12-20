"""Deterministic 3D search over the tessellated surfaces of a STEP assembly."""

import heapq
import math
from itertools import pairwise

import numpy as np

from .robot_systems import bounds


def samples(v, f, pitch):
    """Subdivide long edges. Keep narrow plates even when they have few vertices."""
    yield v
    triangles = v[f]
    for _ in range(22):
        if not len(triangles):
            return
        lengths = np.stack(
            [((triangles[:, i] - triangles[:, (i + 1) % 3]) ** 2).sum(1) for i in range(3)], 1
        )
        which = lengths.argmax(1)
        ids = np.flatnonzero(lengths.max(1) > pitch * pitch)
        if not len(ids):
            return
        if len(ids) > 2_000_000:
            raise ValueError("Surface exceeds routing grid limit")
        start = which[ids]
        a, b, c = [triangles[ids, (start + i) % 3] for i in range(3)]
        mid = (a + b) * 0.5
        yield mid
        triangles = np.concatenate([np.stack([a, mid, c], 1), np.stack([mid, b, c], 1)])


def norm(x):
    return np.linalg.norm(x, axis=-1)


class Grid:
    def __init__(self, tree, libraries):
        from scipy.ndimage import distance_transform_edt

        box = bounds(tree["instances"])
        span = box[3:] - box[:3]
        self.pitch = max(4.0, float(max(span) / 260))
        if self.pitch > 10:
            raise ValueError("Assembly exceeds 2.6 m routing study limit")
        self.origin = box[:3] - self.pitch * 9
        self.dims = np.ceil(span / self.pitch + 19).astype(int)
        occ = np.zeros(tuple(self.dims), bool)
        cache = {}
        self.envelope = box
        for row in tree["instances"]:
            ref = row["ref"]
            meta = tree["definitions"][ref]
            if not meta["triangles"]:
                lo, hi = self.idx(np.reshape(row["bounds"], (2, 3)))
                occ[tuple(slice(i, j + 1) for i, j in zip(lo, hi))] = True
                continue
            if ref not in cache:
                with np.load(libraries[meta["source"]] / (meta["library_ref"] + ".npz")) as mesh:
                    cloud = np.concatenate(list(samples(mesh["v"], mesh["f"], self.pitch * 0.88)))
                # Compact highly tessellated primitives before placing repeated parts.
                _, ii = np.unique(
                    np.rint(cloud / (self.pitch * 0.25)).astype(np.int32), axis=0, return_index=True
                )
                cache[ref] = cloud[ii]
            mat = np.array(row["matrix"])
            pts = cache[ref] @ mat[:3, :3].T + mat[:3, 3]
            occ[tuple(self.idx(pts).T)] = True
        self.distance = (distance_transform_edt(~occ) * self.pitch).astype("f")
        self.reserved = np.full_like(self.distance, 1e5)
        # Keep the search bounded. The shell around the assembly permits connectors to exit.
        for axis in range(3):
            plane = np.swapaxes(self.distance, axis, 0)
            plane[[0, -1]] = 0

    def idx(self, xyz):
        return np.minimum(
            self.dims - 1, np.maximum(0, np.rint((xyz - self.origin) / self.pitch).astype(int))
        )

    def xyz(self, idx):
        return self.origin + np.asarray(idx) * self.pitch

    def reserve(self, points, radius):
        rad = radius + 25
        for a, b in pairwise(points):
            lo = self.idx(np.minimum(a, b) - rad)
            hi = self.idx(np.maximum(a, b) + rad)
            region = tuple(slice(i, j + 1) for i, j in zip(lo, hi))
            pts = self.xyz(np.moveaxis(np.indices(hi - lo + 1), 0, -1) + lo)
            v = b - a
            t = np.clip((pts - a) @ v / (v @ v), 0, 1)
            gap = norm(pts - a - t[..., None] * v) - radius
            self.reserved[region] = np.minimum(self.reserved[region], gap)

    def free(self, radius, gap):
        mask = (self.distance >= radius + gap + self.pitch * 0.76) & (
            self.reserved >= radius + gap + self.pitch * 0.72
        )
        bottom = self.envelope[2] + radius + gap
        mask[:, :, : math.ceil((bottom - self.origin[2]) / self.pitch)] = False
        return mask

    def nearest(self, point, free, reach=35):
        lo = self.idx(point - reach)
        hi = self.idx(point + reach)
        pts = np.argwhere(free[tuple(slice(i, j + 1) for i, j in zip(lo, hi))]) + lo
        if len(pts):
            d = norm(self.xyz(pts) - point)
            i = d.argmin()
            if d[i] <= reach:
                return pts[i]
        return None

    def search(self, start, end, free):
        # Weighted A*. Six-connected steps cannot squeeze diagonally between blockers.
        dims = free.shape
        sx, sy = dims[1] * dims[2], dims[2]
        strides = (sx, -sx, sy, -sy, 1, -1)
        a, b = (int(np.ravel_multi_index(k, dims)) for k in (start, end))
        dist = self.distance.ravel()
        ok = free.ravel()
        target = tuple(map(int, end))
        queue = [(0.0, 0.0, a, 0)]
        parent = {a: None}
        cost = {a: 0.0}
        while queue and len(cost) < 180000:
            _, g, i, last = heapq.heappop(queue)
            if g != cost[i]:
                continue
            if i == b:
                path = []
                while i is not None:
                    path.append(i)
                    i = parent[i]
                return np.stack(np.unravel_index(path[::-1], dims), 1)
            for delta in strides:
                j = i + delta
                if not ok[j]:
                    continue
                step = (
                    1.0 + (0.48 if delta != last else 0.0) + max(0.0, float(dist[j]) - 25) * 0.011
                )
                price = g + step
                if price >= cost.get(j, 1e12):
                    continue
                x, r = divmod(j, sx)
                y, z = divmod(r, sy)
                estimate = abs(x - target[0]) + abs(y - target[1]) + abs(z - target[2])
                cost[j] = price
                parent[j] = i
                heapq.heappush(queue, (price + 1.35 * estimate, price, j, delta))
        return None

    def pull(self, path, free):
        """Visibility shortcut over a stair-stepped route, in grid coordinates."""
        points = [path[0]]
        i = 0
        while i < len(path) - 1:
            j = len(path) - 1
            while j > i + 1:
                ray = np.linspace(path[i], path[j], int(norm(path[j] - path[i]) * 3) + 2)
                if np.all(free[tuple(np.rint(ray).astype(int).T)]):
                    break
                j -= 1
            points.append(path[j])
            i = j
        return self.xyz(points)

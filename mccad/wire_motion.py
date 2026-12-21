"""Independent joint sweeps over tessellated product surfaces and conductor centerlines."""

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .wire_search import norm, samples


def members(scene, move):
    keys = set()
    for target in move.moving:
        if target in scene.rows:
            keys.add(target)
        elif target in scene.tree["groups"]:
            keys.update(
                k
                for k, r in scene.rows.items()
                if r["parent"] == target or r["parent"].startswith(target + ".")
            )
        else:
            raise ValueError("Unknown motion group " + target)
    if not keys:
        raise ValueError("Empty moving selection")
    return keys


def cloud_samples(vertices, faces):
    """Bound memory on large imported faces without diluting the requested pitch."""
    # Slender triangles on long extrusions otherwise cause simultaneous exponential splits.
    yield vertices
    for start in range(0, len(faces), 512):
        yield from list(samples(vertices, faces[start : start + 512], 1.5))[1:]


class Surface:
    """Use assembly coordinates in the reference pose, transform queries rather than meshes."""

    def __init__(self, scene, keys, cache):
        points = []
        owners = []
        names = []
        self.unknown = []
        for key in sorted(keys):
            if key in scene.rows:
                row = scene.rows[key]
                ref = row["ref"]
                meta = scene.tree["definitions"][ref]
                if not meta["triangles"] or not meta["valid"] or meta["kind"] != "Solid":
                    self.unknown.append(key)
                if not meta["triangles"]:
                    continue
                if ref not in cache:
                    with np.load(
                        scene.libraries[meta["source"]] / (meta["library_ref"] + ".npz")
                    ) as mesh:
                        cloud = np.concatenate(list(cloud_samples(mesh["v"], mesh["f"])))
                    scaled = np.round(cloud * 3).astype(np.int64)
                    indices = scaled - scaled.min(axis=0)
                    codes = (indices[:, 0] * 100000 + indices[:, 1]) * 100000 + indices[:, 2]
                    _, ii = np.unique(codes, return_index=True)
                    cache[ref] = cloud[ii]
                mat = np.array(row["matrix"])
                pts = cache[ref] @ mat[:3, :3].T + mat[:3, 3]
            else:
                v, f = scene.added[key].tessellate(0.1)
                pts = np.concatenate(
                    list(samples(np.array([p.toTuple() for p in v]), np.asarray(f), 1.5))
                )
            points.append(pts)
            owners.append(np.full(len(pts), len(names), dtype=np.int32))
            names.append(key)
        self.tree = cKDTree(np.concatenate(points)) if points else None
        self.owners = np.concatenate(owners) if points else None
        self.names = names

    def nearest(self, query, wire):
        if self.tree is None:
            return None
        dist, idx = self.tree.query(query, distance_upper_bound=12 + wire["od_mm"] / 2)
        candidates = np.flatnonzero(np.isfinite(dist))
        for i in candidates[dist[candidates].argsort()]:
            name = self.names[self.owners[idx[i]]]
            if name == wire["source"] and norm(query[i] - query[0]) < 5:
                continue
            if name == wire["target"] and norm(query[i] - query[-1]) < 5:
                continue
            return float(dist[i] - wire["od_mm"] / 2), name, int(i)
        return None


def transform(move, value):
    u = np.array(move.axis) / norm(move.axis)
    pivot = np.array(move.pivot_mm)
    rotation = np.eye(3)
    shift = u * value
    if move.kind == "rotate":
        rotation = Rotation.from_rotvec(np.deg2rad(value) * u).as_matrix()
        shift = pivot - pivot @ rotation.T
    return rotation, shift


def deform(line, rotation, shift, start, end):
    if not start and not end:
        return line
    posed = line @ rotation.T + shift
    if start and end:
        return posed
    # Linear blend in arclength is a kinematic estimate. Report extension separately.
    t = np.r_[0.0, np.cumsum(norm(np.diff(line, axis=0)))]
    t = t[:, None] / t[-1]
    return line + (posed - line) * (t if end else 1 - t)


def neighbors(paths, wires):
    """Check sampled conductors against each other, omitting only common terminal neighborhoods."""
    if len(paths) < 2:
        return {}
    names = list(paths)
    data = np.concatenate(list(paths.values()))
    ids = np.repeat(np.arange(len(names)), [len(v) for v in paths.values()])
    radii = np.array([wires[n]["od_mm"] / 2 for n in names])
    t = cKDTree(data)
    pairs = t.query_pairs(float(2 * max(radii)), output_type="ndarray")
    pairs = pairs[ids[pairs[:, 0]] != ids[pairs[:, 1]]]
    flags = {}
    if not len(pairs):
        return flags
    a, b = pairs.T
    gap = norm(data[a] - data[b]) - radii[ids[a]] - radii[ids[b]]
    for i in np.flatnonzero(gap < -0.01):
        left, right = names[ids[a[i]]], names[ids[b[i]]]
        common = False
        for p, j in (("start_pin", 0), ("end_pin", -1)):
            for q, k in (("start_pin", 0), ("end_pin", -1)):
                if (
                    wires[left][p] == wires[right][q]
                    and norm(data[a[i]] - paths[left][j]) < 5
                    and norm(data[b[i]] - paths[right][k]) < 5
                ):
                    common = True
        if not common:
            flags.setdefault(left, right)
            flags.setdefault(right, left)
    return flags


def analyze(scene, report, paths, request):
    if not request.motions or not paths:
        report["unresolved"].append(
            "No motion evaluated. Supply joint axes, moving occurrences and travel limits with routed wires."
        )
        if not paths:
            return []
    wires = {r["name"]: r for r in report["routes"] if r["name"] in paths}
    cache = {}
    results = []
    allkeys = set(scene.rows) | {m["name"] for m in report["mounts"]}
    from types import SimpleNamespace

    static = SimpleNamespace(
        name="Static",
        moving=[],
        lower=0,
        upper=0,
        samples=1,
        axis=[0, 0, 1],
        kind="rotate",
        pivot_mm=[0, 0, 0],
    )
    for move in request.motions or [static]:
        moving = members(scene, move) if move is not static else set()
        moving.update(m["name"] for m in report["mounts"] if m["host"] in moving)
        stationary = Surface(scene, allkeys - moving, cache)
        mobile = Surface(scene, moving, cache)
        motion = move.model_dump() if move is not static else {}
        frames = []
        values = sorted(
            set(
                [0.0]
                + [float(round(x, 7)) for x in np.linspace(move.lower, move.upper, move.samples)]
            )
        )
        issues = {}
        for v in values:
            rot, offset = transform(move, v)
            posed = {}
            hits = {}
            short = {}
            extensions = {}
            gaps = {}
            for name, pts in paths.items():
                wire = wires[name]
                line = deform(pts, rot, offset, wire["source"] in moving, wire["target"] in moving)
                posed[name] = line
                required = norm(line[-1] - line[0]) - wire["length_mm"] - wire["extra_mm"]
                if required > 0.05:
                    short[name] = round(float(required), 2)
                change = (
                    norm(np.diff(line, axis=0)).sum()
                    - norm(np.diff(pts, axis=0)).sum()
                    - wire["extra_mm"]
                )
                if change > 0.1:
                    extensions[name] = round(float(change), 2)
                found = [
                    x
                    for x in (
                        stationary.nearest(line, wire),
                        mobile.nearest((line - offset) @ rot, wire),
                    )
                    if x is not None
                ]
                if found:
                    distance, owner, index = min(found)
                    if distance < request.clearance_mm:
                        gaps[name] = {
                            "body": owner,
                            "gap_mm": round(distance, 3),
                            "at_mm": line[index].round(2).tolist(),
                        }
                        if distance < 0:
                            hits[name] = owner
            contacts = neighbors(posed, wires)
            # Compact physical witnesses for individual small runs and their diagrams.
            preview = {}
            if len(paths) <= 4:
                for key, line in posed.items():
                    preview[key] = (
                        line[np.linspace(0, len(line) - 1, min(len(line), 48), dtype=int)]
                        .round(3)
                        .tolist()
                    )
            frames.append(
                {
                    "preview_mm": preview,
                    "value": v,
                    "short_mm": short,
                    "stretch_mm": extensions,
                    "proximity": gaps,
                    "contacts": hits,
                    "wire_contacts": contacts,
                }
            )
            for reason, values_by_wire in (
                ("reach", short),
                ("clearance", gaps),
                ("body", hits),
                ("wire", contacts),
                ("flex", extensions),
            ):
                for key in values_by_wire:
                    issues.setdefault(key, set()).add(reason)
        motion.update(
            poses=frames,
            screened=len(paths),
            moving_count=len(moving),
            unresolved_bodies=mobile.unknown + stationary.unknown,
            flags={k: sorted(v) for k, v in issues.items()},
        )
        if not report.get("fit"):
            pose = next(f for f in frames if not f["value"])
            report["fit"] = {
                "sampled": True,
                "basis": "Sampled proximity only, not intersecting solid volumes",
                "tested": len(paths),
                "unresolved": motion["unresolved_bodies"],
                "overlaps": [],
                "contacts": pose["contacts"],
                "wire_contacts": pose["wire_contacts"],
                "proximity": pose["proximity"],
            }
        if move is not static:
            results.append(motion)
        del stationary, mobile
    report["unresolved"].append(
        "Independent sampled poses, surface mesh spacing up to 1.5 mm before thinning, 5 mm host-end exclusion. Flex is interpolated between pin motions. Combined poses, continuous clearance, clamping, true slack shape, bend fatigue and connector access remain unverified."
    )
    return results

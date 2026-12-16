"""Geometric hypotheses only. Inputs are positions, axes, surface sizes and opaque IDs."""

from collections import Counter, defaultdict

import numpy as np

from .mechanism_geometry import geometry, signed_axis
from .packages import save

PARALLEL = 1 - 1e-7
EPS = 1e-5


def make_group(kind, rows, detail, alternative, **metrics):
    return {
        "kind": kind,
        "instances": [r["instance"] for r in rows],
        "evidence": detail,
        "ambiguity": alternative,
        "measurements": metrics,
    }


def shaft_fits(outer, inner, cfg):
    """Only overlapping external and internal bands. Never treat a bore as a drive surface."""
    if not inner:
        return []
    bores = np.array([b["center"] for b in inner])
    axes = np.array([b["axis"] for b in inner])
    radii = np.array([b["diameter_mm"] for b in inner])
    lengths = np.array([b["length_mm"] for b in inner])
    found = {}
    for a in outer:
        d = a["diameter_mm"]
        axis = np.array(a["axis"])
        diff = radii - d
        candidates = np.flatnonzero(
            (diff >= -EPS) & (diff <= cfg.fit_ratio * d + EPS) & (abs(axes @ axis) >= PARALLEL)
        )
        if not len(candidates):
            continue
        delta = bores[candidates] - a["center"]
        axial = delta @ axis
        offset = np.linalg.norm(delta - axial[:, None] * axis, axis=1)
        span = np.minimum(
            np.minimum(lengths[candidates], a["length_mm"]),
            (lengths[candidates] + a["length_mm"]) / 2 - abs(axial),
        )
        angle = np.linalg.norm(np.cross(axes[candidates], axis), axis=1)
        # Conservative offset bound across the entire bore, including slight tilt.
        error = offset + lengths[candidates] * angle / 2
        for i in np.flatnonzero((2 * error <= diff[candidates] + EPS) & (span >= 0.2 * d)):
            j = candidates[i]
            b = inner[j]
            key = a["instance"], b["instance"]
            if key[0] == key[1] or (
                key in found and found[key]["measurements"]["overlap_mm"] >= span[i]
            ):
                continue
            found[key] = make_group(
                "shaft_in_bore",
                [a, b],
                "External band inside a coaxial bore with positive axial overlap",
                "A fastener, press fit or fixed spacer can have this geometry. Rotation is unverified.",
                shaft_diameter_mm=d,
                bore_diameter_mm=radii[j],
                diametral_clearance_mm=max(0.0, diff[j]),
                center_offset_mm=offset[i],
                overlap_mm=span[i],
                surfaces=[a, b],
            )
            if len(found) > 10000:
                raise ValueError("Too many mating pairs. Split the assembly")
    return sorted(found.values(), key=lambda g: -g["measurements"]["overlap_mm"])


def rows_of_bands(bands, cfg):
    """Find maximal contiguous runs in a common plane, independent of world axes."""
    if len(bands) < 3:
        return []
    centers = np.array([b["center"] for b in bands])
    lengths = np.array([b["length_mm"] for b in bands])
    diameters = np.array([b["diameter_mm"] for b in bands])
    axes = np.array([b["axis"] for b in bands])
    hits = {}
    work = 0
    for i in range(len(bands)):
        d = diameters[i]
        axis = axes[i]
        length = lengths[i]
        is_rod = length / d >= cfg.min_aspect
        if not is_rod and length > d:
            continue
        peers = np.flatnonzero(
            (abs(diameters - d) <= cfg.similarity * d + EPS)
            & (abs(lengths - length) <= cfg.similarity * length + EPS)
            & (abs(axes @ axis) >= PARALLEL)
        )
        if len(peers) < 3:
            continue
        delta = centers[peers] - centers[i]
        axial = delta @ axis
        radial = delta - axial[:, None] * axis
        off = np.linalg.norm(radial, axis=1)
        if is_rod:
            allowed = (abs(axial) <= cfg.similarity * length + EPS) & (
                lengths[peers] >= cfg.min_aspect * diameters[peers]
            )
            neighbor = np.flatnonzero(
                allowed & (off > 0.5 * d) & (off <= cfg.max_pitch_ratio * d + EPS)
            )
        else:
            allowed = (off <= max(EPS, 0.002 * d)) & (lengths[peers] <= diameters[peers])
            neighbor = [None]
        work += len(peers) * len(neighbor)
        if work > 15000000:
            raise ValueError("Dense repeated pattern. Split into smaller assemblies")
        for j in neighbor:
            if is_rod:
                direction = radial[j] / off[j]
                if direction[np.argmax(abs(direction))] < 0:
                    continue
                distance = radial @ direction
                residual = np.linalg.norm(radial - distance[:, None] * direction, axis=1)
                mask = allowed & (residual <= cfg.similarity * d + EPS)
            else:
                direction = axis
                distance = axial
                residual = off
                mask = allowed
            order = np.flatnonzero(mask)
            order = order[np.argsort(distance[order])]
            # A new sequence starts at an endpoint or after a large break.
            start = int(np.flatnonzero(peers[order] == i)[0])
            if start and distance[order[start - 1]] >= -cfg.max_pitch_ratio * d - EPS:
                continue
            run = order[start:]
            breaks = np.flatnonzero(np.diff(distance[run]) > cfg.max_pitch_ratio * d + EPS)
            if len(breaks):
                run = run[: breaks[0] + 1]
            if len(run) < 3:
                continue
            ids = peers[run]
            pitch = np.diff(distance[run])
            widths = (diameters if is_rod else lengths)[ids]
            gaps = pitch - (widths[1:] + widths[:-1]) / 2
            if min(gaps) < -EPS:
                continue
            items = [bands[k] for k in ids]
            key = frozenset(b["instance"] for b in items)
            if len(key) != len(items) or key in hits:
                continue
            if is_rod:
                # Use measured centerline distances for gaps, not projected pitch.
                gaps = (
                    np.linalg.norm(np.diff(radial[run], axis=0), axis=1)
                    - (widths[1:] + widths[:-1]) / 2
                )
                kind = "parallel_row"
                reason = "Overlapping parallel cylindrical spans in a straight row"
                alt = "A roller bed, fixed bars, standoffs or repeated fasteners can all match."
            else:
                kind = "coaxial_stack"
                reason = "Repeated short cylindrical bands at separate stations on a common axis"
                alt = "Wheels, pulleys, bearings or stationary spacers can all match."
            hits[key] = make_group(
                kind,
                items,
                reason,
                alt,
                surfaces=items,
                direction=direction.tolist(),
                pitch_mm=pitch.tolist(),
                gap_mm=gaps.tolist(),
                max_line_error_mm=float(max(residual[run])),
                span_mm=float(sum(pitch) + 0.5 * (widths[0] + widths[-1])),
            )
    # Prefer a complete line over any of its subsets. Crossing rows may share a member.
    groups = []
    taken = defaultdict(set)
    for key, g in sorted(
        hits.items(), key=lambda x: (-len(x[0]), -x[1]["measurements"]["span_mm"])
    ):
        if set.intersection(*(taken[x] for x in key)):
            continue
        for x in key:
            taken[x].add(len(groups))
        groups.append(g)
    return groups


def curved_paths(bands, cfg):
    """Recover bending rows via mutual nearest neighbors in the transverse plane.

    Do not bridge a branch or pick one of several equidistant neighbors. Closed
    cycles have no endpoints and are outside this open-chain detector.
    """
    rods = [b for b in bands if b["length_mm"] >= cfg.min_aspect * b["diameter_mm"]]
    if len(rods) < 4:
        return []
    axes = np.array([b["axis"] for b in rods])
    centers = np.array([b["center"] for b in rods])
    lengths = np.array([b["length_mm"] for b in rods])
    diameters = np.array([b["diameter_mm"] for b in rods])
    near = []
    for i, axis in enumerate(axes):
        d = diameters[i]
        length = lengths[i]
        delta = centers - centers[i]
        along = delta @ axis
        pitch = np.linalg.norm(delta - along[:, None] * axis, axis=1)
        ok = (
            (abs(diameters - d) <= cfg.similarity * d + EPS)
            & (abs(lengths - length) <= cfg.similarity * length + EPS)
            & (abs(axes @ axis) >= PARALLEL)
            & (abs(along) <= cfg.similarity * length + EPS)
            & (pitch >= 0.5 * (diameters + d) - EPS)
            & (pitch <= cfg.max_pitch_ratio * d + EPS)
        )
        js = np.flatnonzero(ok)
        if len(js) > 2:
            js = js[np.argsort(pitch[js])]
            if pitch[js[2]] - pitch[js[1]] <= EPS:
                js = js[pitch[js] < pitch[js[1]] - EPS]
        near.append(set(js[:2]))
    adj = [{k for k in peers if i in near[k]} for i, peers in enumerate(near)]
    chains = []
    for i, peers in enumerate(adj):
        if len(peers) != 1:
            continue
        path = [i]
        todo = peers
        while todo:
            j = next(iter(todo))
            todo = adj[j] - {path[-1]}
            path.append(j)
        if path[0] > path[-1] or len(path) < 4:
            continue
        axis = axes[i]
        delta = centers[path] - centers[i]
        along = delta @ axis
        transverse = delta - along[:, None] * axis
        step = np.diff(transverse, axis=0)
        pitch = np.linalg.norm(step, axis=1)
        unit = step / pitch[:, None]
        turns = np.degrees(np.arccos(np.clip(np.sum(unit[:-1] * unit[1:], axis=1), -1, 1)))
        if (
            min(abs(axes[path] @ axis)) < PARALLEL
            or np.ptp(along) > cfg.similarity * min(lengths[path]) + EPS
            or max(turns) > 60
            or max(turns) < 5
        ):
            continue
        sizes = diameters[path]
        gap = pitch - (sizes[1:] + sizes[:-1]) / 2
        if min(gap) < -EPS:
            continue
        chain = [rods[k] for k in path]
        chains.append(
            make_group(
                "parallel_path",
                chain,
                "A bending chain of similar parallel cylinders with mutual nearest neighbors",
                "The path has no inferred direction. These could be rollers, fixed bars or a frame.",
                surfaces=chain,
                pitch_mm=pitch.tolist(),
                gap_mm=gap.tolist(),
                turn_deg=turns.tolist(),
                span_mm=float(sum(pitch) + 0.5 * (sizes[0] + sizes[-1])),
            )
        )
    return chains


def sphere_rings(spheres):
    """A regular polygon of equal spheres can be a bearing race. Test full 3D circles."""
    by_size = defaultdict(list)
    for b in spheres:
        by_size[round(b["diameter_mm"], 5)].append(b)
    groups = []
    for d, balls in by_size.items():
        if len(balls) < 6 or d <= 0:
            continue
        p = np.array([b["center"] for b in balls])
        used = set()
        for i, x in enumerate(p):
            if i in used:
                continue
            v = p - x
            dist = np.linalg.norm(v, axis=1)
            neighbors = np.argsort(dist)[:7]
            neighbors = [k for k in neighbors if d - EPS <= dist[k] <= 4 * d]
            for j in neighbors:
                if i in used:
                    break
                for k in neighbors:
                    if j >= k or abs(dist[j] - dist[k]) > 0.01 * d:
                        continue
                    n = np.cross(v[j], v[k])
                    if np.linalg.norm(n) < 1e-6 * d * d:
                        continue
                    n = signed_axis(n / np.linalg.norm(n))
                    center = x + np.linalg.solve(
                        np.array([v[j], v[k], n]), [dist[j] ** 2 / 2, dist[k] ** 2 / 2, 0]
                    )
                    radius = np.linalg.norm(x - center)
                    radial = p - center
                    ring = np.flatnonzero(
                        (abs(radial @ n) < 0.01 * d)
                        & (abs(np.linalg.norm(radial, axis=1) - radius) < 0.01 * d)
                    )
                    if len(ring) < 6 or used.intersection(ring):
                        continue
                    e = (x - center) / radius
                    angles = np.arctan2(radial[ring] @ np.cross(n, e), radial[ring] @ e)
                    ids = ring[np.argsort(angles)]
                    if not np.allclose(
                        np.diff(np.r_[np.sort(angles), np.min(angles) + 2 * np.pi]),
                        2 * np.pi / len(ids),
                        rtol=0.01,
                    ):
                        continue
                    used.update(ids)
                    groups.append(
                        make_group(
                            "sphere_ring",
                            [balls[k] for k in ids],
                            "Equal spheres at regular intervals on a complete circle",
                            "A race or circular array is plausible. Load, retention and motion are unknown.",
                            center=center.tolist(),
                            axis=n.tolist(),
                            pitch_diameter_mm=2 * radius,
                            diameter_mm=d,
                            spheres=[balls[k] for k in ids],
                        )
                    )
                    break
    return groups


def link_end_fits(groups, fits):
    """Look for a separate coaxial fit at each end. This is not a joint constraint."""
    if not fits:
        return
    centers = np.array([g["measurements"]["surfaces"][0]["center"] for g in fits])
    axes = np.array([g["measurements"]["surfaces"][0]["axis"] for g in fits])
    for g in groups:
        if g["kind"] not in {"parallel_row", "parallel_path"}:
            continue
        evidence = []
        for roller in g["measurements"]["surfaces"]:
            axis = np.array(roller["axis"])
            delta = centers - roller["center"]
            along = delta @ axis
            radial = np.linalg.norm(delta - along[:, None] * axis, axis=1)
            length = roller["length_mm"]
            d = roller["diameter_mm"]
            ok = (
                (abs(axes @ axis) >= PARALLEL)
                & (radial <= max(EPS, 0.002 * d))
                & (abs(abs(along) - length / 2) <= min(2 * d, length / 4))
            )
            ends = [
                [
                    fits[j]["id"]
                    for j in np.flatnonzero(ok & (sign * along > 0))
                    if roller["instance"] not in fits[j]["instances"]
                ]
                for sign in (-1, 1)
            ]
            evidence.append(
                {"instance": roller["instance"], "negative_end": ends[0], "positive_end": ends[1]}
            )
        g["end_fits"] = evidence
        g["matched_both_ends"] = sum(
            bool(e["positive_end"] and e["negative_end"]) for e in evidence
        )
        if g["matched_both_ends"] == len(evidence):
            g["hypothesis"] = "supported_roller_bank"
            g["ambiguity"] = (
                "Coaxial fits at every end also occur on stationary tubes. No drive or contact is proven."
            )


def group_banks(lines):
    """Do not count a short segment or repeated end shafts as another roller bank."""
    banks = []
    for g in lines:
        if g.get("hypothesis") != "supported_roller_bank":
            continue
        segments = g["measurements"]["surfaces"]
        for parent in banks:
            other = parent["measurements"]["surfaces"]
            if len(segments) > len(other):
                continue

            def aligned(a, b):
                if a["instance"] == b["instance"]:
                    return True
                if a["length_mm"] >= b["length_mm"]:
                    return False
                axis = np.array(b["axis"])
                delta = np.array(a["center"]) - b["center"]
                return (
                    abs(axis @ a["axis"]) >= PARALLEL
                    and np.linalg.norm(np.cross(delta, axis)) <= 0.002 * b["diameter_mm"]
                    and abs(delta @ axis) <= (a["length_mm"] + b["length_mm"]) / 2
                )

            if all(any(aligned(a, b) for b in other) for a in segments):
                g["coaxial_parent_id"] = parent["id"]
                g["hypothesis"] = "part_of_larger_pattern"
                break
        else:
            banks.append(g)
    return [g["id"] for g in banks]


def recognize(primitives, cfg):
    info, bands, balls = primitives
    outer = [b for b in bands if b["external"]]
    inner = [b for b in bands if not b["external"]]
    if len(outer) > 12000 or len(outer) * len(inner) > 60000000 or len(balls) > 3500:
        raise ValueError("Split the assembly for pairwise feature matching")
    # One vote per body for a row. A tie cannot determine the working surface.
    by_id = defaultdict(list)
    for x in outer:
        by_id[x["instance"]].append(x)
    selected = []
    for options in by_id.values():

        def area(x):
            return x["diameter_mm"] * x["length_mm"]

        options.sort(key=area, reverse=True)
        if len(options) == 1 or area(options[1]) < 0.999 * area(options[0]):
            selected.append(options[0])
    fits = shaft_fits(outer, inner, cfg)
    lines = rows_of_bands(selected, cfg)
    rings = sphere_rings(balls)
    lines.extend(curved_paths(selected, cfg))
    # Review the largest repeated surfaces first. This is not a probability.
    lines.sort(
        key=lambda g: -sum(s["diameter_mm"] * s["length_mm"] for s in g["measurements"]["surfaces"])
    )
    groups = lines + rings + fits
    for i, g in enumerate(groups):
        g["id"] = i
    link_end_fits(lines, fits)
    banks = group_banks(lines)
    counts = Counter(g["kind"] for g in groups)
    seen = {k for g in groups for k in g["instances"]}
    summary = dict(
        **info,
        source=cfg.source,
        method="analytic-brep-v1",
        uses_labels=False,
        exterior_candidates=len(selected),
        candidate_counts=dict(counts),
        supported_bank_ids=banks,
        candidates=len(groups),
        matched_occurrences=len(seen),
        unmatched_occurrences=info["occurrences"] - len(seen),
        simulation_started=False,
        throughput_per_second=None,
        unknowns=[
            "functional roles and actuation",
            "product size and material",
            "entry and exit conditions",
            "drive speed and load",
        ],
        scope="Geometric candidates only. IDs identify placed bodies. Gaps are local to the measured surfaces. No interference, motion or rate validation.",
    )
    return summary, groups


def scan(cfg, root):
    primitives = geometry(cfg.source)
    summary, groups = recognize(primitives, cfg)
    save(root, "mechanisms.json", groups)
    save(root, "surfaces.json", {"cylinders": primitives[1], "spheres": primitives[2]})
    return summary

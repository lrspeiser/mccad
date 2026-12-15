"""Generate rails in a declared installation corridor and freeze the shortlist before validation."""

from itertools import combinations
from types import SimpleNamespace

import numpy as np
from shapely.geometry import LineString

from .experiments import upstream
from .guide_physics import profile
from .packages import save
from .roller_measure import geometry, witness
from .roller_recovery import check_start, compact, effects, ledger, metrics, replays, run_set
from .roller_scene import Solver
from .roller_studies import Entry
from .roller_trials import frame, guide_solids, make_samples, summarize
from .spatial_transfer import paired


def generate(cfg):
    rng = np.random.default_rng(cfg.seed)
    seen = set()
    for i in range(cfg.candidates):
        rails = []
        for rail in cfg.rails:
            y, lo, hi = np.array(rail.stations_mm).T
            x = rng.uniform(lo, hi) if i else (lo + hi) / 2
            rails.append(np.column_stack([np.round(x, 3), y]).tolist())
        key = str(rails)
        if key in seen:
            continue
        seen.add(key)
        yield {"name": f"rail-{i + 1:03}", "rails_mm": rails}


def config(cfg, base, d, shift=0.0):
    return {
        "walls": [((np.array(w) + [shift, 0.0]) * 0.001).tolist() for w in d["rails_mm"]],
        "height": cfg.height_mm * 0.001,
        "thickness": cfg.thickness_mm * 0.001,
        "bank": base["bank"] | {"wall_bottom": cfg.bottom_mm * 0.001},
    }


def valid_release(cfg, d, source, base):
    from shapely.geometry import Point

    lines = [LineString(p) for p in d["rails_mm"]]
    if any(a.distance(b) < cfg.thickness_mm + cfg.clearance_mm for a, b in combinations(lines, 2)):
        return False
    for p in d["rails_mm"]:
        poly = profile(p, cfg.thickness_mm)
        if poly.geom_type != "Polygon" or poly.interiors or not poly.is_valid:
            return False
    axes = frame(source)
    for layout in source.layouts:
        margin = np.linalg.norm(layout.jitter_mm) + base["diameter"] * 500
        for pt in layout.centers_mm:
            x, y, z = axes @ (np.subtract(pt, source.origin_mm))
            dz = max(cfg.bottom_mm - z, z - cfg.bottom_mm - cfg.height_mm, 0.0)
            if dz >= margin:
                continue
            for dx in cfg.shifts_mm:
                for line in lines:
                    dr = max(line.distance(Point(x - dx, y)) - cfg.thickness_mm * 0.5, 0.0)
                    if np.hypot(dr, dz) < margin:
                        return False
    return True


def box(shape):
    b = shape.BoundingBox()
    return np.array([b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax])


def separation(a, b):
    return float(np.linalg.norm(np.maximum(0.0, np.maximum(a[:3] - b[3:], b[:3] - a[3:]))))


def installed_check(scene, cfg, source):
    import cadquery as cq

    tree, ids, load = geometry(scene["source"])
    frame_axes = frame(source)
    placements = {k: np.array(r["bounds"]) for k, r in ids.items()}
    shapes = {}
    for i, r in enumerate(scene["base"]["bank"]["drums"]):
        axis = frame_axes.T @ r.get("axis", [1, 0, 0])
        center = (frame_axes.T @ r["center"]) * 1000 + source.origin_mm
        k = f"tread-envelope-{i + 1}"
        obj = cq.Solid.makeCylinder(
            r["radius"] * 1000,
            r["half"] * 2000,
            tuple(center - r["half"] * 1000 * axis),
            tuple(axis),
        )
        shapes[k] = obj
        placements[k] = box(obj)
    envelopes = list(shapes.values())

    def audit(guides):
        closest = None
        for g in guides:
            gbox = box(g)
            for lower, k in sorted((separation(gbox, v), k) for k, v in placements.items()):
                if closest and lower >= closest["distance_mm"]:
                    break
                if (
                    lower >= cfg.clearance_mm
                    and closest is None
                    and k in ids
                    and not tree["definitions"][ids[k]["ref"]]["valid"]
                ):
                    # A disjoint bounding box is sufficient for the requested clearance.
                    closest = {"instance": k, "distance_mm": lower, "method": "lower bound"}
                    break
                try:
                    if k not in shapes:
                        meta = tree["definitions"][ids[k]["ref"]]
                        if not meta["valid"] or meta["kind"] != "Solid":
                            if lower >= cfg.clearance_mm:
                                closest = {
                                    "instance": k,
                                    "distance_mm": lower,
                                    "method": "lower bound",
                                }
                                break
                            return {"status": "unknown", "instance": k}
                        shapes[k] = load(k)
                    other = shapes[k]
                    dist = g.distance(other)
                    if not np.isfinite(dist):
                        return {"status": "unknown", "instance": k}
                    # OCC surface distance alone can miss complete containment.
                    if lower == 0.0 and dist >= cfg.clearance_mm:
                        common = g.intersect(other)
                        if not common.isValid():
                            return {"status": "unknown", "instance": k}
                        if abs(common.Volume()) > 1e-6:
                            dist = 0.0
                    if dist < cfg.clearance_mm:
                        return {"status": "blocked", "instance": k, "distance_mm": dist}
                    if closest is None or dist < closest["distance_mm"]:
                        closest = {"instance": k, "distance_mm": dist, "method": "solid"}
                except (ValueError, RuntimeError):
                    return {"status": "unknown", "instance": k}
        return {"status": "clear", "closest": closest}

    def inspect(d, shift):
        params = config(cfg, scene["base"], d, shift)
        pose = SimpleNamespace(
            origin_mm=np.array(source.origin_mm) + frame_axes[2] * cfg.bottom_mm,
            across=source.across,
            forward=source.forward,
        )
        solids = guide_solids(pose, {"fitted": params}, params)
        if not all(g.isValid() and len(g.Solids()) == 1 for g in solids):
            return {"status": "invalid"}, []
        return audit(solids), solids

    return inspect, envelopes, len(ids)


def ranked(cfg, source, scene, solver, train, root):
    base = scene["base"] | {"duration": cfg.search_s}
    designs = []
    rejected = []
    for d in generate(cfg):
        if valid_release(cfg, d, source, base):
            designs.append(d)
        else:
            rejected.append(d)
    if not designs:
        raise ValueError("No rail clears the entry envelope")
    rows = [{"name": "Installed", "rails_mm": []}] + designs
    for scale in cfg.wheel_scales:
        drums = [
            r | {"ratio": r["ratio"] * scale} if "axis" in r else r for r in base["bank"]["drums"]
        ]
        scenario = base | {"bank": base["bank"] | {"drums": drums}}
        overrides = [{}] + [config(cfg, scenario, d) for d in designs]
        results = run_set(solver, scenario, overrides, train, 1, cfg.search_s)

        def score(runs):
            return sum(row["passed"] - cfg.loss_penalty * row["lost"] for row in runs)

        reference = score(results[0])
        for d, runs in zip(rows, results, strict=True):
            if scale == 1:
                d.update(summarize(runs, train, None, cfg.search_s))
            d.setdefault("training_gains", []).append(score(runs) - reference)
    for row in rows:
        row["worst_gain"] = min(row["training_gains"])
    rows[1:] = sorted(
        rows[1:],
        key=lambda r: (
            -r["worst_gain"],
            -sum(r["training_gains"]),
            -r["complete"],
            r["lost"],
            r["mean_capped_s"],
            r["name"],
        ),
    )
    compact(root, "search.json", {"trials": train, "ranking": rows, "entry_rejected": rejected})
    ledger(root, "ranking.csv", rows)
    return rows


def shortlist(cfg, source, scene, rows, root):
    inspect, envelopes, n = installed_check(scene, cfg, source)
    winners = []
    fits = []
    for row in rows[1:]:
        # Skip near-identical alternatives to keep the shortlist informative.
        if any(
            np.max(np.abs(np.vstack(d["rails_mm"]) - np.vstack(row["rails_mm"]))) < cfg.thickness_mm
            for d in winners
        ):
            continue
        checks = []
        for dx in cfg.shifts_mm:
            check, parts = inspect(row, dx)
            checks.append({"shift_mm": dx} | check)
            if check["status"] != "clear":
                break
            if dx == 0:
                nominal = parts
        fits.append({"name": row["name"], "checks": checks})
        if not all(c["status"] == "clear" for c in checks):
            continue
        name = row["name"]
        witness(root, name + ".step", nominal)
        witness(root, name + "-context.step", nominal + envelopes)
        winners.append(row)
        if len(winners) == cfg.finalists:
            break
    save(
        root,
        "fit.json",
        {"tested_placements": n, "contact_envelopes": len(envelopes), "candidates": fits},
    )
    return winners, fits, n


def redesign(cfg, root):
    from .roller_movies import search_movie, study_movie

    meta, read = upstream(cfg.handle, {"roller-recovery"})
    info = read("summary.json")
    settings = read("settings.json")
    settings["layouts"] = [Entry.model_validate(x) for x in settings["layouts"]]
    source = SimpleNamespace(**settings)
    if len(cfg.wheel_scales) > 1 and not source.wheels:
        raise ValueError("Wheel scale sensitivity needs angled wheels")
    if cfg.search_s > source.deadline_s:
        raise ValueError("Search horizon must be within the evaluation deadline")
    work = sum(len(x.centers_mm) for x in source.layouts) * len(source.speeds_m_s)
    budget = (
        work
        * (
            (cfg.candidates + 1) * cfg.training_blocks * cfg.search_s * len(cfg.wheel_scales)
            + (cfg.finalists * len(cfg.shifts_mm) + 1)
            * cfg.validation_blocks
            * source.duration_s
            * 3
        )
        * 1000
        / source.step_ms
    )
    if budget > 450000000:
        raise ValueError("Reduce search or validation size")
    scene = read("scene.json")
    base = scene["base"]
    solver = Solver(scene["surfaces"])
    source.speeds_m_s = [v * info["calibration"]["gain"] for v in source.speeds_m_s]
    source.repeats = cfg.training_blocks
    train = make_samples(source, base)
    check_start(solver, base, train)
    rows = ranked(cfg, source, scene, solver, train, root)
    winners, fits, n = shortlist(cfg, source, scene, rows, root)
    summary = {
        "source": scene["source"],
        "baseline": meta["run"],
        "simulated_candidates": len(rows) - 1,
        "train_cases": len(train),
        "wheel_scales": cfg.wheel_scales,
        "validation_scale": 1.0,
        "audited": len(fits),
        "installed_bodies": n,
        "finalists": [w["name"] for w in winners],
        "scope": "Screening only. Static assembly clearance and sampled offsets do not verify attachments, motion, strength or manufacturability. Continuous drive, selected boundaries, imposed load and material ranges.",
    }
    if not winners:
        return summary | {"decision": "No CAD-clear candidate. Revise the rail corridor."}
    if cfg.validation_seed == source.seed:
        raise ValueError("Use a validation seed distinct from training")
    source.seed = cfg.validation_seed if cfg.validation_seed is not None else source.seed + 1
    source.repeats = cfg.validation_blocks
    trials = make_samples(source, base)
    preload = check_start(solver, base, trials)
    configs = [{}]
    keys = [{"name": "Installed", "shift_mm": 0.0}]
    for dx in [0.0] + [x for x in cfg.shifts_mm if x != 0]:
        for w in winners:
            configs.append(config(cfg, base, w, dx))
            keys.append({"name": w["name"], "shift_mm": dx})
    coarse, fine = [run_set(solver, base, configs, trials, k, source.deadline_s) for k in [1, 2]]
    scores = []
    breakdown = []
    for j, key in enumerate(keys):
        stats = metrics(
            fine[j], coarse[j], trials, source.deadline_s, info["target_s"], info["tolerance_s"]
        )
        scores.append(
            key
            | stats
            | paired(fine[0], fine[j], trials)
            | effects(fine[0], fine[j], info["target_s"])
        )
        for attr in ("layout", "speed"):
            for value in dict.fromkeys(t[attr] for t in trials):
                indices = [i for i, t in enumerate(trials) if t[attr] == value]
                breakdown.append(
                    key
                    | {"group": attr, "value": value}
                    | summarize(
                        [fine[j][i] for i in indices],
                        [trials[i] for i in indices],
                        None,
                        source.deadline_s,
                    )
                )
    compact(
        root,
        "validation.json",
        {"seed": source.seed, "trials": trials, "keys": keys, "coarse": coarse, "fine": fine},
    )
    ledger(root, "scores.csv", scores)
    ledger(root, "breakdown.csv", breakdown)
    diff = [b["passed"] - a["passed"] for a, b in zip(fine[0], fine[1], strict=True)]
    chosen = list(dict.fromkeys([int(np.argmax(diff)), int(np.argmin(diff))]))
    spills = [
        i for i, (a, b) in enumerate(zip(fine[0], fine[1], strict=True)) if b["lost"] > a["lost"]
    ]
    if spills and spills[0] not in chosen:
        chosen.append(spills[0])
    k = len(winners) + 1
    clips = [
        replays(solver, base, trials, configs[:k], [c["name"] for c in keys[:k]], fine[:k], i)
        for i in chosen
    ]
    compact(root, "playback.json", clips)
    study_movie(root, scene, clips, info["target_s"], configs[:k])
    search_movie(root, scene, rows, winners, scores, fits, cfg)
    primary = [r for r in scores if r["name"] == winners[0]["name"]]
    stronger = all(
        r["clean_cases"] > 0
        and r["resampled_delta"][0] > 0
        and r["coarse_exits"] > scores[0]["coarse_exits"]
        and r["lost"] <= scores[0]["lost"]
        and r["clean_complete"] >= scores[0]["clean_complete"]
        and r["complete"] >= scores[0]["complete"]
        for r in primary
    )
    return summary | {
        "validation_seed": source.seed,
        "max_start_compression": preload,
        "scores": scores,
        "shown": chosen,
        "lead": winners[0]["name"],
        "passes_screen": stronger,
        "decision": "Prototype candidate only"
        if stronger
        else "Hold for further testing. See matched effects and sensitivity.",
    }

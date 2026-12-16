"""Time intervals carry independent visibility, occupancy and command evidence."""

from itertools import groupby, pairwise
from math import dist
from statistics import median


def runs(flags):
    i = 0
    for state, items in groupby(flags):
        end = i + sum(1 for _ in items)
        if state:
            yield i, end
        i = end


def local_motion(records, box, fps):
    """Report only observed contiguous positions inside this zone, in reference pixels."""
    x0, y0, x1, y1 = box
    sequences = {}
    for r in records:
        for obj in r["spots"]:
            x, y = obj["point"]
            if not (x0 <= x < x1 and y0 <= y < y1):
                continue
            series = sequences.setdefault(obj["track"], [])
            if not series or series[-1][-1][0] != r["i"] - 1:
                series.append([])
            series[-1].append((r["i"], [x, y]))
    track, segment = max(
        ((track, segment) for track, seq in sequences.items() for segment in seq),
        key=lambda pair: len(pair[1]),
        default=(None, []),
    )
    if len(segment) < 3:
        return None
    first, a = segment[0]
    last, b = segment[-1]
    return {
        "track": track,
        "first_sample": first,
        "last_sample": last,
        "span_s": round((last - first) / fps, 4),
        "start_px": a,
        "end_px": b,
        "net_px": round(dist(a, b), 2),
        "coverage": round(len(segment) / len(records), 3),
    }


def diagnose(cfg, info, records):
    t0 = info["start_s"]
    fps = info["fps"]

    def time(i):
        return round(min(t0 + i / fps, info["end_s"]), 5)

    def span(i, j):
        return {"start_s": time(i), "end_s": time(j), "duration_s": round(time(j) - time(i), 5)}

    seen = {}
    filled = {}
    zones = {}
    events = []
    advice = []
    for z in cfg.zones:
        values = [r["zones"][z.name] for r in records]
        seen[z.name] = [v is not None for v in values]
        pulses = []
        occupied = [False] * len(values)
        for i, j in runs(v is not None and v >= z.threshold for v in values):
            if j - i < z.min_samples:
                continue
            occupied[i:j] = [True] * (j - i)
            pulses.append(
                span(i, j)
                | {
                    "peak": max(values[i:j]),
                    "clipped": i == 0
                    or j == len(values)
                    or values[i - 1] is None
                    or values[j] is None,
                }
            )
        counts = []
        for scale in (0.8, 1.0, 1.2):
            threshold = min(1.0, scale * z.threshold)
            n = sum(
                j - i >= z.min_samples
                and i > 0
                and j < len(values)
                and values[i - 1] is not None
                and values[j] is not None
                for i, j in runs(v is not None and v >= threshold for v in values)
            )
            counts.append({"threshold": round(threshold, 5), "complete": n})
        filled[z.name] = occupied
        zones[z.name] = {
            "occupied_intervals": pulses,
            "sensitivity": counts,
            "visible_samples": sum(seen[z.name]),
            "unknown_samples": values.count(None),
            "occupied_samples": sum(occupied),
            "complete_intervals": sum(not p["clipped"] for p in pulses),
        }
    boxes = {z.name: z.box for z in cfg.zones}
    for rel in cfg.transfers:
        a, b = rel.upstream, rel.downstream

        def eligible(i, rel=rel):
            return not rel.active or any(
                w.start_s <= time(i) and time(i + 1) <= w.end_s for w in rel.active
            )

        # Reject edge samples of short downstream flashes, but never infer a clear gate while hidden.
        flags = [
            seen[a][i] and seen[b][i] and filled[a][i] and not filled[b][i] and eligible(i)
            for i in range(len(records))
        ]
        gaps = []
        for i, j in runs(flags):
            if span(i, j)["duration_s"] < rel.max_gap_s:
                continue
            event = span(i, j) | {
                "upstream": a,
                "downstream": b,
                "command": "declared active" if rel.active else "unknown",
                "previous_pulse": bool(i and filled[b][i - 1]),
                "next_pulse": bool(j < len(flags) and filled[b][j]),
                "crowded_fraction": round(sum(r["crowded"] for r in records[i:j]) / (j - i), 3),
            }
            event["upstream_coverage_range"] = [
                min(r["zones"][a] for r in records[i:j]),
                max(r["zones"][a] for r in records[i:j]),
            ]
            event["downstream_peak"] = max(r["zones"][b] for r in records[i:j])
            event["upstream_motion"] = local_motion(records[i:j], boxes[a], fps)
            gaps.append(event)
            events.append(event)
        if gaps:
            intervals = zones[b]["occupied_intervals"]
            # Exclude intervals crossing observations with unknown downstream visibility.
            off = [
                y["start_s"] - x["end_s"]
                for x, y in pairwise(intervals)
                if not x["clipped"]
                and not y["clipped"]
                and all(seen[b][round((x["end_s"] - t0) * fps) : round((y["start_s"] - t0) * fps)])
            ]
            bracketed = [g for g in gaps if g["previous_pulse"] and g["next_pulse"]]
            longest = max(bracketed or gaps, key=lambda e: e["duration_s"])
            advice.append(
                {
                    "where": [a, b],
                    "motion_scope": "Longest continuous target track within the upstream region of each interval. Net image displacement can miss reversals. An absent track means unresolved motion.",
                    "interval": [longest["start_s"], longest["end_s"]],
                    "median_between_pulses_s": round(median(off), 4) if off else None,
                    "bracketed_gaps": len(bracketed),
                    "finding": f"{len(gaps)} sustained intervals with {a} occupied and no accepted {b} pulse.",
                    "verify": (
                        "Check drive speed and current against the commanded interval."
                        if rel.active
                        else "Verify the drive was commanded on. Compare synchronized speed and current before changing geometry."
                    ),
                    "experiment": "Repeat at low and high loading. If interruptions recur only under load, test a removable tapered guide or relief at the transition, holding speed constant. Compare visible gaps with the original.",
                }
            )
        if not zones[b]["complete_intervals"]:
            advice.append(
                {
                    "where": [a, b],
                    "finding": "No complete downstream pulse. This channel cannot establish throughput.",
                    "verify": "Check framing and segmentation with a known passage. Confirm which path was enabled.",
                }
            )
    events.sort(key=lambda x: x["start_s"])
    tracks = {}
    for r in records:
        for obj in r["spots"]:
            tracks.setdefault(obj["track"], []).append(r["i"])
    return {
        "zones": zones,
        "events": events,
        "advice": advice,
        "samples": len(records),
        "tracking_samples": sum(bool(r["spots"]) for r in records),
        "continuous_tracks": sum(len(v) >= 3 for v in tracks.values()),
        "camera_unknown": sum("matrix" not in r for r in records),
        "crowded_samples": sum(r["crowded"] for r in records),
        "scope": "Observed mask intervals only. Overlap, lighting, projection and occlusion can hide transfers. An interruption is not proof of a mechanical jam. No inferred forces, individual throughputs or automatic design release.",
    }


def summary(d):
    return {
        k: d[k]
        for k in [
            "samples",
            "tracking_samples",
            "continuous_tracks",
            "camera_unknown",
            "crowded_samples",
            "scope",
        ]
    } | {
        "zones": {
            name: {k: v for k, v in z.items() if k != "occupied_intervals"}
            for name, z in d["zones"].items()
        },
        "interruptions": len(d["events"]),
        "longest": sorted(d["events"], key=lambda e: -e["duration_s"])[:10],
        "advice": d["advice"],
        "cad": d.get(
            "cad",
            {
                "state": "unregistered",
                "reason": "No matching STEP revision and plane calibration. Results in image coordinates only.",
            },
        ),
    }

"""Presentation timing in seconds and rigid insertion offsets in assembly coordinates."""

import json
import math
from hashlib import sha256


def assemble(plan, stages, duration):
    """Compile non-overlapping stages. Each occurrence has one final seat in the plan."""
    parts = plan["model"]["occurrences"]
    seen = set()
    captions = []
    tracks = {}
    previous = 0
    for title, start, end, groups in stages:
        if not previous <= start < end <= duration:
            raise ValueError("stages must be chronological and bounded")
        previous = end
        captions.append({"title": title, "start_s": start, "end_s": end})
        for ids, offset, stagger, spin in groups:
            if not ids or not 0 <= stagger < end - start:
                raise ValueError("empty group or invalid stagger")
            for i, group in enumerate(ids):
                delay = stagger * i / max(1, len(ids) - 1)
                if not group:
                    raise ValueError("empty insertion")
                for key in group:
                    if key in seen or key not in parts:
                        raise ValueError("duplicate or unknown occurrence " + key)
                    seen.add(key)
                    tracks[key] = {
                        "start_s": round(start + delay, 5),
                        "end_s": round(end - stagger + delay, 5),
                        "from_mm": list(offset),
                        "spin_turns": spin,
                    }
    if seen != set(parts) or seen != set(plan["placements"]):
        raise ValueError("timeline does not cover the assembled model")
    return {
        "version": "assembly-sequence.v1",
        "duration_s": duration,
        "stages": captions,
        "tracks": tracks,
        "placements_sha256": placement_hash(plan),
        "scope": "Illustrative rigid insertion paths. Final poses use the compiled model. No tool motion or dynamic certification.",
    }


def placement_hash(plan):
    data = json.dumps(plan["placements"], sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def instrument_sequence(plan):
    units = sorted(
        key for key in plan["model"]["frames"] if key.startswith("unit_") and "_joint_" not in key
    )

    def parallel(*suffixes):
        return [[u + "_" + s for s in suffixes] for u in units]

    def screws(pattern):
        return [[f"{u}_{pattern.format(i)}" for u in units] for i in (0, 3, 1, 2)]

    stages = [
        ("Mounting plate", 0.32, 1.65, [([["plate"]], (0, -450, -80), 0, 0)]),
        ("Flanged trays", 1.65, 3, [(parallel("base"), (0, 0, 360), 0.22, 0)]),
        (
            "Populated boards",
            3.05,
            4.65,
            [(parallel("pcb", "j1", "r1", "r2"), (0, 0, 445), 0.24, 0)],
        ),
        ("Board screws", 4.65, 5.85, [(screws("board_screw_{}"), (0, 0, 445), 0.44, 1.6)]),
        ("Enclosure lids", 5.9, 7.18, [(parallel("lid"), (0, 0, 360), 0.22, 0)]),
        ("Lid screws", 7.18, 8.35, [(screws("lid_screw_{}"), (0, 0, 240), 0.4, 1.6)]),
        ("Mounting washers", 8.35, 9.3, [(screws("joint_{}_upper"), (0, 0, 220), 0.25, 0)]),
        ("Socket head screws", 9.3, 10.45, [(screws("joint_{}_bolt"), (0, 0, 240), 0.4, 0)]),
        ("Lower washers", 11.05, 12, [(screws("joint_{}_lower"), (0, 0, -250), 0.28, 0)]),
        ("Hex nuts", 12, 13.27, [(screws("joint_{}_nut"), (0, 0, -265), 0.36, -2)]),
    ]
    if "frame_rail_0" in plan["placements"]:
        ids = sorted(key for key in plan["model"]["frames"] if key.startswith("frame_joint_"))

        def groups(role):
            return [[name + "_" + role] for name in ids]

        stages.extend(
            [
                (
                    "Backing strips",
                    13.3,
                    14.65,
                    [([["frame_rail_0"], ["frame_rail_1"]], (0, 0, -225), 0.25, 0)],
                ),
                (
                    "Frame washers",
                    14.7,
                    15.9,
                    [
                        (groups("upper"), (0, 0, 200), 0.26, 0),
                        (groups("lower"), (0, 0, -180), 0.26, 0),
                    ],
                ),
                ("Frame screws", 15.95, 17.35, [(groups("bolt"), (0, 0, 260), 0.35, 0)]),
                ("Frame nuts", 17.4, 18.8, [(groups("nut"), (0, 0, -185), 0.35, -2)]),
            ]
        )
        return assemble(plan, stages, 21)
    return assemble(plan, stages, 16)


def smooth(t):
    x = max(0, min(t, 1))
    return x * x * (3 - 2 * x)


def sample(track, time_s):
    """Offset and extra local Z rotation. None means the part has not entered the scene."""
    if time_s < track["start_s"]:
        return None
    if time_s >= track["end_s"]:
        return (0.0, 0.0, 0.0), 0.0
    t = (time_s - track["start_s"]) / (track["end_s"] - track["start_s"])
    # Cover the long approach quickly, then decelerate at the seating surface.
    remaining = (1 - smooth(t)) ** 1.65
    return tuple(d * remaining for d in track["from_mm"]), 2 * math.pi * track["spin_turns"] * (
        1 - smooth((t - 0.38) / 0.62)
    )


def access_sequence(plan, report):
    stages = []
    for title, key, start, end, offset, spin in [
        ("Frame", "frame", 0.25, 1.35, (0, -380, -60), 0),
        ("Thrust washer", "thrust", 1.35, 2.18, (0, 0, 170), 0),
        ("Sleeve", "sleeve", 2.18, 3.02, (0, 0, 175), 0),
        ("Cover", "leaf", 3.05, 4.15, (0, 0, 210), 0),
        ("Retaining washer", "retainer", 4.16, 4.93, (0, 0, 170), 0),
        ("M4 screw", "bolt", 4.95, 5.8, (0, 0, 165), 0),
        ("Lower washer", "lower", 6.4, 7.2, (0, 0, -195), 0),
        ("Nut", "nut", 7.2, 8, (0, 0, -200), -2),
    ]:
        stages.append((title, start, end, [([[key]], offset, 0, spin)]))
    return assemble(plan, stages, 12) | {
        "joint": {
            "start_s": 9.4,
            "end_s": 11.4,
            "moving": ["leaf"],
            "pivot_mm": report["pivot_mm"],
            "travel_deg": report["travel_deg"],
            "profile": "quintic",
            "simulation_duration_s": report["dynamics"]["duration_s"],
        }
    }

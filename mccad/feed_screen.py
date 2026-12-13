"""Continuous centerline transport screen for paired, uncalibrated case replay."""

import itertools
from dataclasses import dataclass
from math import dist, exp
from random import Random

from .qualification import Event, Run, evaluate

BALL_SPACING_M = 0.150114
MOVE_SCALE = {"stock": 1.10, "passive": 0.56, "active": 0.84}

# Sampled design centerlines in metre coordinates with source-facing identifiers.
PATHS = {
    "stock-left": [
        ((-0.10, 0.280, 0.228), "intake:1.10"),
        ((-0.10, 0.147, 0.196), "roller-floor:1.11.30"),
        ((-0.211, 0.015, 0.173), "separator:1.11.31"),
        ((-0.211, -0.104, 0.192), "left-ramp:1.8"),
        ((-0.211, -0.188, 0.303), "left-inlet:1.9"),
    ],
    "stock-right": [
        ((0.10, 0.280, 0.228), "intake:1.10"),
        ((0.10, 0.147, 0.196), "roller-floor:1.11.30"),
        ((0.210, 0.015, 0.173), "separator:1.11.31"),
        ((0.210, -0.104, 0.192), "right-ramp:1.4"),
        ((0.210, -0.188, 0.303), "right-inlet:1.6"),
    ],
    "single-cross": [
        ((-0.10, 0.280, 0.228), "intake:1.10"),
        ((-0.13, 0.147, 0.196), "roller-floor:1.11.30"),
        ((-0.211, 0.015, 0.173), "entry-roller:1.11.32:5"),
        ((0.081, 0.015, 0.173), "cross-feed:added-belt"),
        ((0.210, 0.015, 0.173), "guide:prototype-support-guide"),
        ((0.210, -0.104, 0.192), "right-ramp:1.4"),
        ((0.210, -0.188, 0.303), "right-inlet:1.6"),
    ],
}


@dataclass
class Piece:
    id: str
    release: float
    route: str
    friction: float
    s: float = 0.0
    v: float = 0.0
    dwell: float = 0.0
    terminal: bool = False
    placed: bool = False
    segment: int = 0


def length(path):
    running = 0
    offsets = [0.0]
    for p, q in itertools.pairwise(path):
        running += dist(p[0], q[0])
        offsets.append(running)
    return offsets


def simulate(design, seed, load, protocol, protocol_sha, source, step=0.002, outlet="both"):
    """Solve a one-degree-of-freedom surrogate. It cannot establish physical throughput."""
    count = protocol["intake_loads"][load]
    delay = protocol["accepted_to_command_delay_s"] + protocol["settling_motion_duration_s"]
    horizon = protocol["horizon_s"]
    rng = Random(seed)
    all_routes = {"stock-left": "left", "stock-right": "right", "single-cross": "right"}
    pieces = []
    for idx in range(count):
        route = "stock-left" if idx % 2 == 0 else "stock-right"
        if outlet != "both" and design == "stock":
            route = "stock-" + outlet
        if route == "stock-left" and design != "stock":
            route = "single-cross"
        pieces.append(
            Piece(
                id=f"fuel-{idx + 1}",
                release=delay + idx * protocol["feed_interval_s"] + rng.uniform(0, 0.025),
                route=route,
                friction=rng.uniform(0.68, 1.28),
            )
        )
    paths = {key: length(path) for key, path in PATHS.items()}
    events = [Event(ball=p.id, time_s=0, kind="accepted") for p in pieces]
    events += [
        Event(ball=p.id, time_s=protocol["settling_motion_duration_s"], kind="reseated")
        for p in pieces
    ]
    live = list(pieces)
    for tick in range(round(horizon / step)):
        t = tick * step
        if t < delay:
            continue
        if not live:
            break
        accepted_outlet = set()
        leaders = {}
        for p in sorted(
            live, key=lambda a: (len(PATHS[a.route]) - a.segment, paths[a.route][-1] - a.s, a.id)
        ):
            if t < p.release:
                continue
            route = p.route
            end = paths[route][-1]
            if p.segment + 1 < len(paths[route]) - 1 and p.s >= paths[route][p.segment + 1]:
                p.segment += 1
                events.append(
                    Event(
                        ball=p.id, time_s=t, kind="contact", geometry_id=PATHS[route][p.segment][1]
                    )
                )
            final_leg = len(PATHS[route]) - 1 - p.segment <= 2
            lane = all_routes[route] if final_leg else route
            remaining = end - p.s
            closest = leaders.get(lane)
            if closest is not None:
                maximum = max(0.0, remaining - closest - BALL_SPACING_M)
            else:
                maximum = float("inf")
            # Bracket uncertain friction with a seed-locked proxy factor shared across designs.
            nominal = MOVE_SCALE[design] if route == "single-cross" else MOVE_SCALE["stock"]
            if route == "single-cross" and p.segment in (2, 3):
                nominal *= 0.70 if design == "active" else 0.28
            desired = nominal / (1.45 * p.friction)
            p.v = desired + (p.v - desired) * exp(-step / 0.125)
            advanced = min(p.v * step, maximum)
            p.s += advanced
            p.dwell = p.dwell + step if p.placed and advanced < step * 0.02 else 0.0
            if not p.placed and closest is not None and maximum <= 1e-12:
                p.dwell += max(0.0, t - p.release)
            p.placed |= p.s > 0
            leaders[lane] = end - p.s
            if p.s >= end and lane not in accepted_outlet:
                events.append(
                    Event(ball=p.id, time_s=t, kind="delivered", outlet=all_routes[route])
                )
                p.terminal = True
                accepted_outlet.add(lane)
            elif p.dwell > protocol["jam_dwell_s"]:
                events.append(
                    Event(
                        ball=p.id, time_s=t, kind="jammed", geometry_id=PATHS[route][p.segment][1]
                    )
                )
                p.terminal = True
        live = [p for p in live if not p.terminal]
    events.extend(Event(ball=p.id, time_s=horizon, kind="retained") for p in live)
    run = Run(
        design=design,
        seed=seed,
        load=load,
        source=source,
        protocol_sha256=protocol_sha,
        horizon_s=horizon,
        provenance="simulated",
        events=events,
    )
    result = evaluate(run)
    return run, result

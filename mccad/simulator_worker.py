"""Numerical adapters executed with isolated imports and a single validated JSON case."""

import json
import math
import os
import sys


def lever(params):
    import pymunk as pm

    length = params["effort_arm_mm"] / 1000
    tip = params["contact_arm_mm"] / 1000
    gap = params["gap_mm"] / 1000
    torque = params["force_n"] * length
    inertia = params["mass_kg"] * length * length / 3
    space = pm.Space()
    body = pm.Body(params["mass_kg"], inertia)
    pivot = pm.PivotJoint(space.static_body, body, (0, 0))
    radius = tip / 100
    finger = pm.Circle(body, radius, (tip, 0))
    floor = -gap - radius
    plane = pm.Segment(space.static_body, (-tip, floor), (2 * tip, floor), 0)
    space.add(body, pivot, finger, plane)
    hits = []

    def first_contact(arbiter, space, data):
        hits.append(abs(body.angle))

    space.on_collision(None, None, begin=first_contact)
    dt = math.sqrt(math.pi * inertia / torque) / 20000
    time = 0
    if gap > 0:
        for i in range(20005):
            body.torque = -torque
            space.step(dt)
            if hits:
                time = (i + 1) * dt
                break
        if not hits:
            raise ValueError("Could not resolve initial contact")
    angle = math.degrees(hits[0]) if hits else 0
    return {
        "summary": f"Rigid stop at {angle:.3f} degrees after {time * 1000:.3f} ms"
        if gap
        else "Already touching at the initial position. No free travel.",
        "contact_deg": round(angle, 5),
        "time_ms": round(time * 1000, 6),
        "time_step_ms": round(dt * 1000, 8) if gap else 0,
        "ideal_initial_force_ratio": round(length / tip, 4),
        "assumptions": "Uniform rod inertia about a fixed pivot, rest start, constant torque. No gravity or friction.",
        "limits": "Planar proxy only. First touch does not establish cutting, deformation, slip or actual CAD clearance.",
    }


def production(params):
    import simpy

    env = simpy.Environment()
    times = params["station_seconds"]
    stations = [simpy.Resource(env) for _ in times]

    def unit():
        for station, duration in zip(stations, times):
            with station.request() as slot:
                yield slot
                yield env.timeout(duration)

    for _ in range(params["units"]):
        env.process(unit())
    env.run()
    return {
        "summary": f"{params['units']} units in {env.now:.2f} s, slowest station {times.index(max(times)) + 1}",
        "elapsed_seconds": round(env.now, 6),
        "bottleneck_seconds": max(times),
        "assumptions": "All units released together. One server per station, fixed times, unlimited buffers.",
        "limits": "Timing model only. Excludes setup, downtime, scrap and transport unless included in station times.",
    }


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    case = json.load(sys.stdin)
    print(json.dumps({"pymunk": lever, "simpy": production}[case["engine"]](case), allow_nan=False))

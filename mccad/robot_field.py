"""Full-size field, fixed heading swerve translation, discrete possession and L1 drops."""

import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs
from .packages import publish_files, save
from .robot_compare import DriveSpec, RobotMission
from .robot_sim import G, dynamics
from .validation import Strict

# Approximate REEFSCAPE field in metres. See docs/reefscape.md for source and simplifications.
LENGTH, WIDTH = 17.548, 8.052
CENTER = 4.489
RADIUS = 0.832 / math.cos(math.pi / 6)
LIP = 0.4572
CORAL_R = 0.05715


def field():
    from shapely.geometry import box

    reefs = [
        [
            (cx + RADIUS * math.cos(a), WIDTH / 2 + RADIUS * math.sin(a))
            for a in [math.pi / 6 + i * math.pi / 3 for i in range(6)]
        ]
        for cx in (CENTER, LENGTH - CENTER)
    ]
    stations = [
        [(x, y), (abs(x - 1.65), y), (x, abs(y - 1.23))] for x in (0, LENGTH) for y in (0, WIDTH)
    ]
    # Planar keepouts for the two central structure supports.
    supports = [
        list(box(LENGTH / 2 - 0.18, y - 0.18, LENGTH / 2 + 0.18, y + 0.18).exterior.coords)
        for y in (1.87, WIDTH - 1.87)
    ]
    return {
        "length_m": LENGTH,
        "width_m": WIDTH,
        "reefs": reefs,
        "corners": stations,
        "supports": supports,
    }


XY = Annotated[list[Annotated[float, Field(ge=0, le=18)]], Field(min_length=2, max_length=2)]


class Action(Strict):
    xy: XY
    action: Literal["move", "collect", "drop"] = "move"


class Routine(Strict):
    """Blue alliance frame. +x forward. One preloaded coral, additional pieces on carpet."""

    start: XY = Field(default_factory=lambda: [7.60, 4.026])
    pieces: list[XY] = Field(default_factory=lambda: [[7.38, 5.30], [7.38, 2.75]], max_length=24)
    preload: bool = True
    actions: list[Action] = Field(
        default_factory=lambda: [
            Action(xy=[6.35, 4.026], action="drop"),
            Action(xy=[6.56, 5.30], action="collect"),
            Action(xy=[6.35, 4.20], action="drop"),
            Action(xy=[6.56, 2.75], action="collect"),
            Action(xy=[6.35, 3.85], action="drop"),
        ],
        min_length=1,
        max_length=64,
    )
    duration_s: float = Field(default=15, gt=0, le=150)
    retarget_pickups: bool = False
    pickup_s: float = Field(default=1.0, ge=0.05, le=15)
    release_s: float = Field(default=0.8, ge=0.05, le=15)
    pickup_tolerance_m: float = Field(default=0.12, gt=0, le=0.4)
    speed_limit_mps: float = Field(default=3, ge=0.05, le=8)
    brake_mps2: float = Field(default=3, ge=0.1, le=15)
    blockers: list[XY] = Field(default_factory=list, max_length=24)
    trough_depth_m: float = Field(default=0.25, gt=0.115, le=0.6)


class FieldTest(Strict):
    routine: Routine = Field(default_factory=Routine)
    drive: DriveSpec = Field(default_factory=DriveSpec)
    mission: RobotMission = Field(default_factory=RobotMission)
    mass_kg: float = Field(gt=0, le=500)
    # Physical configuration about the robot's center in metres. Rear, front, half-width.
    rear_m: float = Field(gt=0, le=4)
    front_m: float = Field(gt=0, le=4)
    half_width_m: float = Field(gt=0, le=4)
    pickup_enabled: bool = True
    pickup_x_m: float = Field(ge=0, le=4)
    release_x_m: float = Field(
        ge=0, le=4, description="Rearward distance to coral center at release"
    )
    release_z_m: float = Field(gt=0, le=4)
    exit_mps: float = Field(default=0, ge=0, le=6)
    accel_limit_mps2: float = Field(default=4, gt=0, le=20)

    @model_validator(mode="after")
    def aggregate(self):
        if self.drive.extra_mass_per_corner_kg:
            raise ValueError("Supply total mass including wheels and set extra corner mass to zero")
        return self


def route_environment(routine):
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union

    world = field()
    obstacles = [Polygon(p) for k in ("reefs", "corners", "supports") for p in world[k]]
    obstacles.extend(Point(xy).buffer(0.5) for xy in routine.blockers)
    return unary_union(obstacles), box(0, 0, LENGTH, WIDTH)


def route(test, *, trace=True, environment=None):
    from shapely.geometry import box

    plan = test.routine
    obstacles, inside = environment or route_environment(plan)

    def footprint(p):
        x, y = p
        return box(x - test.rear_m, y - test.half_width_m, x + test.front_m, y + test.half_width_m)

    time = 0.0
    history = []
    events = []
    held = plan.preload
    available = list(enumerate(plan.pieces))
    scored = 0
    points = 0
    state = "complete"
    start = plan.start
    source = test.mission
    load = dynamics(0, test.mass_kg, test.drive, source, False)
    brake = min(plan.brake_mps2, test.accel_limit_mps2, G * source.friction)

    def record(xy, phase, flight=None):
        if trace:
            history.append(
                {
                    "t_s": round(time, 6),
                    "xy": xy,
                    "phase": phase,
                    "held": held,
                    "coral": flight,
                    "scored": scored,
                    "on_floor": [i for i, _ in available],
                }
            )

    record(start, "start")
    for index, a in enumerate(plan.actions):
        finish = a.xy
        if a.action == "collect" and plan.retarget_pickups and available:
            _, piece = min(
                available,
                key=lambda pair: math.dist((finish[0] + test.pickup_x_m, finish[1]), pair[1]),
            )
            finish = [piece[0] - test.pickup_x_m, piece[1]]
        # The convex hull is the exact swept volume of a translating rectangular footprint.
        sweep = footprint(start).union(footprint(finish)).convex_hull
        if not inside.covers(sweep) or obstacles.intersects(sweep):
            state = "obstructed route"
            events.append(
                {"action": a.action, "status": state, "segment": index, "t_s": time, "xy": finish}
            )
            break
        length = math.dist(start, finish)
        speed = 0.0
        s = 0.0
        dt = 0.02
        xy = start
        while length - s > 1e-8 and time < plan.duration_s - 1e-9:
            step = min(dt, plan.duration_s - time)
            force, _, volts = load(
                speed, source.friction, source.open_v, source.battery_mohm / 1000
            )
            if volts < source.min_bus_v or (force <= 0 and speed <= 0):
                state = "drive unavailable"
                break
            # Speed permitting a full stop after the current trapezoidal step.
            remaining = length - s
            cap = max(
                0.0,
                math.sqrt(
                    max(0.0, (brake * step / 2) ** 2 + 2 * brake * (remaining - speed * step / 2))
                )
                - brake * step / 2,
            )
            next_v = max(
                0.0,
                min(
                    plan.speed_limit_mps,
                    cap,
                    speed + step * min(test.accel_limit_mps2, force / test.mass_kg),
                ),
            )
            if remaining <= speed * step / 2 + 1e-9 and speed > 0:
                step = 2 * remaining / speed
                next_v = 0.0
            s = min(length, s + 0.5 * (speed + next_v) * step)
            speed = next_v
            time += step
            xy = [x + (y - x) * s / length for x, y in zip(start, finish, strict=True)]
            record(xy, "drive")
        if state != "complete":
            break
        if length - s > 1e-8:
            state = "time limit"
            break
        start = finish
        x, y = start
        result = "arrived"
        delay = {"collect": plan.pickup_s, "drop": plan.release_s, "move": 0}[a.action]
        if time + delay > plan.duration_s:
            state = "time limit"
            break
        time += delay
        if a.action == "collect":
            if not test.pickup_enabled:
                result = "pickup height"
            elif held:
                result = "already carrying"
            else:
                hits = [
                    (math.dist((x + test.pickup_x_m, y), piece), i, piece) for i, piece in available
                ]
                if hits and min(hits)[0] <= plan.pickup_tolerance_m:
                    _, i, piece = min(hits)
                    available.remove((i, piece))
                    held = True
                    result = "collected"
                else:
                    result = "out of reach"
        if a.action == "drop":
            result = "empty"
            if held:
                held = False
                z = test.release_z_m
                t = math.sqrt(max(0, 2 * (z - LIP - CORAL_R) / G))
                x0 = x - test.release_x_m
                end = x0 - test.exit_mps * t
                target = CENTER + 0.832
                for frame in range(21):
                    elapsed = t * frame / 20
                    if frame:
                        time += t / 20
                    if time > plan.duration_s + 1e-8:
                        state = "time limit"
                        break
                    record(
                        start, "flight", [x0 - test.exit_mps * elapsed, y, z - 0.5 * G * elapsed**2]
                    )
                if state != "complete":
                    break
                if (
                    z >= LIP + CORAL_R
                    and target - plan.trough_depth_m + CORAL_R <= end <= target - CORAL_R
                    and abs(y - WIDTH / 2) <= RADIUS / 2 - 0.151
                    and end + CORAL_R <= x - test.rear_m
                ):
                    scored += 1
                    points += 3 if time <= 15 else 2
                    result = "L1"
                else:
                    result = "missed"
        events.append(
            {
                "action": a.action,
                "status": result,
                "segment": index,
                "t_s": round(time, 5),
                "xy": start,
            }
        )
        record(start, result)
    summary = {
        "state": state,
        "time_s": round(min(time, plan.duration_s), 5),
        "scored": scored,
        "coral_points": points,
        "collected": sum(e["status"] == "collected" for e in events),
        "carrying": held,
    }
    if trace:
        summary.update(events=events, frames=history, field=field(), inputs=test.model_dump())
    return summary


def robot_field(request: FieldTest) -> dict[str, object]:
    """Replay a fixed-heading swerve mission on a full-size 2025 field. Screen swept paths, finite pieces, pickup, drop flight, L1 and timeout. Download the time series by handle."""
    result = route(request)
    return evidence("field-trial", request, result)


def evidence(name, request, result):
    parent = outputs() / "v2"
    parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=parent) as work:
        root = Path(work)
        save(root, "inputs.json", request.model_dump())
        save(root, name + ".json", result)
        return publish_files(
            root,
            {
                "status": "review_only",
                "variant": name,
                "summary": {
                    k: v for k, v in result.items() if k not in ("field", "frames", "inputs")
                },
                "limits": "Illustrative drive, point pickup and simplified trough. No contact dynamics, alignment error, defense or official score.",
            },
        )

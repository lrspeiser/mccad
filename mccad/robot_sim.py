"""Two independent ODE integrations and a SPICE load replay for planar drive trials."""

import csv
import math
import shutil
import subprocess
from itertools import product
from pathlib import Path

import numpy as np

G = 9.80665
LIMIT = 15.0
DT = 0.002


def dynamics(r, mass, drive, task, turn):
    """Return torque (or thrust), bus current and voltage at a given speed."""
    factor = r if turn else 1.0

    def load(speed, mu, voltage, resistance):
        amps = (
            voltage - drive.auxiliary_a * resistance - 12 * factor * speed / drive.free_speed_mps
        ) / (12 / drive.stall_current_a + resistance)
        demand = amps * drive.stall_force_n / drive.stall_current_a
        if np.isscalar(speed):
            current = max(0.0, min(amps, drive.current_limit_a))
            traction = max(
                0.0,
                min(
                    demand,
                    drive.current_limit_a * drive.stall_force_n / drive.stall_current_a,
                    mu * mass * G,
                ),
            )
        else:
            current = np.clip(amps, 0, drive.current_limit_a)
            traction = np.minimum(
                current * drive.stall_force_n / drive.stall_current_a, mu * mass * G
            )
        total = current + drive.auxiliary_a
        return factor * (traction - task.rolling * mass * G), total, voltage - total * resistance

    return load


def trial(root, name, case, robot, task, turn):
    import mujoco
    from scipy.integrate import solve_ivp

    radius = math.hypot(robot.track_mm, robot.wheelbase_mm) / 2000
    mass = case["mass_kg"]
    inertia = case["yaw_inertia_kg_m2"]
    denominator = inertia if turn else mass
    target = math.radians(task.turn_deg) if turn else task.distance_m
    load = dynamics(radius, mass, robot.drive, task, turn)
    inputs = task.friction, task.open_v, task.battery_mohm / 1000

    def event(t, y):
        return y[0] - target

    event.terminal = True

    def rhs(t, y):
        return y[1], load(y[1], *inputs)[0] / denominator

    dof = 'type="hinge" axis="0 0 1"' if turn else 'type="slide" axis="0 1 0"'
    xml = f'''<mujoco><option gravity="0 0 0" timestep="{DT}" integrator="Euler"/>
    <worldbody><body><joint {dof}/><inertial pos="0 0 0" mass="{mass}" diaginertia="{inertia} {inertia} {inertia}"/></body></worldbody></mujoco>'''
    (root / f"{name}.xml").write_text(xml)
    model = mujoco.MjModel.from_xml_string(xml)
    state = mujoco.MjData(model)
    times = solve_ivp(rhs, (0, LIMIT), (0, 0), events=event, max_step=0.04, rtol=1e-8, atol=1e-10)
    ref = float(times.t_events[0][0]) if times.t_events[0].size else None
    rows = []
    finish = None
    while state.time < LIMIT:
        speed = float(state.qvel[0])
        force, amps, bus = load(speed, *inputs)
        rows.append((float(state.time), float(state.qpos[0]), speed, force, amps, bus))
        if state.qpos[0] >= target:
            finish = state.time - DT * (state.qpos[0] - target) / (state.qpos[0] - rows[-2][1])
            break
        if force <= 0 and speed <= 0:
            break
        state.qfrc_applied[0] = force
        mujoco.mj_step(model, state)
    unit = "rad" if turn else "m"
    with (root / f"{name}.csv").open("w") as out:
        writer = csv.writer(out)
        writer.writerow(["time_s", unit, unit + "_s", "torque_nm" if turn else "force_n", "a", "v"])
        writer.writerows(rows)
    error = abs(ref - finish) if ref and finish else None
    return {
        "mujoco_s": finish,
        "scipy_s": ref,
        "difference_s": error,
        "consistent": bool(error is not None and error < 0.006),
        "peak_acceleration": max(x[3] for x in rows) / denominator,
        "end_speed": speed,
        "min_bus_v": min(x[-1] for x in rows),
    }, rows


def replay(root, name, task, rows):
    """Replay emitted currents, independent of motion integration."""
    bundled = Path(__file__).resolve().parents[1] / "bin/ngspice"
    exe = str(bundled) if bundled.is_file() else shutil.which("ngspice")
    data = name + "-bus.dat"
    circuit = name + ".cir"
    pwl = "\n".join(f"+ {s[0]:.9f} {s[-2]:.9f}" for s in rows)
    end = max(rows[-1][0], DT)
    (root / circuit).write_text(f"""Outpace series supply replay
Vpack pack 0 {task.open_v}
Rpack pack bus {task.battery_mohm / 1000}
Iload bus 0 PWL(
{pwl}
+ )
.control
tran {DT / 2} {end}
wrdata {data} v(bus)
quit
.endc
.end
""")
    if not exe:
        return {"status": "unavailable"}
    try:
        subprocess.run(
            [exe, "-n", "-b", circuit], cwd=root, timeout=12, capture_output=True, check=True
        )
        samples = np.loadtxt(root / data, ndmin=2)
        if not np.isfinite(samples).all() or samples[-1, 0] < end - 1e-6:
            raise ValueError("incomplete electrical replay")
        expected = np.interp(samples[:, 0], [r[0] for r in rows], [r[-1] for r in rows])
        delta = float(np.max(abs(samples[:, 1] - expected)))
        return {
            "status": "passed" if delta < 0.005 else "divergent",
            "max_error_v": delta,
            "min_bus_v": float(min(samples[:, 1])),
        }
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"status": "failed"}


def perturbations(root, name, task, robot, case):
    grid = np.array(
        list(
            product(
                np.linspace(0.8, 1.2, 5) * task.friction,
                [task.open_v - 0.5, task.open_v, task.open_v + 0.5],
                np.linspace(0.7, 1.3, 5) * task.battery_mohm / 1000,
            )
        )
    )
    mu, v, res = grid.T
    mass = case["mass_kg"]
    radius = math.hypot(robot.track_mm, robot.wheelbase_mm) / 2000
    columns = [mu, v, res * 1000]
    ok = np.ones(len(mu), bool)
    for turn in (False, True):
        load = dynamics(radius, mass, robot.drive, task, turn)
        denom = case["yaw_inertia_kg_m2"] if turn else mass
        target = math.radians(task.turn_deg) if turn else task.distance_m
        limit = (task.max_turn_s if turn else task.max_sprint_s) or LIMIT
        speed = np.zeros_like(mu)
        distance = np.zeros_like(mu)
        end = np.zeros_like(mu)
        f, _, bus = load(speed, mu, v, res)
        active = f > 0
        if not turn:
            columns.append(bus)
            ok &= (bus >= task.min_bus_v) & (f / denom <= case["acceleration_limit_mps2"])
        for i in range(round(LIMIT / DT)):
            if not active.any():
                break
            speed[active] += DT * load(speed, mu, v, res)[0][active] / denom
            distance[active] += speed[active] * DT
            done = active & (distance >= target)
            end[done] = DT * (i + 1 - (distance[done] - target) / (DT * speed[done]))
            active[done] = False
        ok &= (end > 0) & (end <= limit)
        columns.append(end)
        if not turn:
            stop = speed**2 / (2 * np.minimum(mu * G, case["brake_limit_mps2"]))
            if task.max_stop_m:
                ok &= stop <= task.max_stop_m
            columns.append(stop)
    np.savetxt(
        root / f"{name}-sensitivity.csv",
        np.column_stack([*columns, ok]),
        delimiter=",",
        fmt="%.8g",
        header="friction,open_v,resistance_mohm,min_bus_v,sprint_s,ideal_stop_m,turn_s,drive_pass",
        comments="",
    )
    return int(ok.sum()), len(ok)


def simulate(root, name, case, robot, task):
    sprint, rows = trial(root, name + "-sprint", case, robot, task, False)
    turn, _ = trial(root, name + "-turn", case, robot, task, True)
    spice = replay(root, name, task, rows)
    count, total = perturbations(root, name, task, robot, case)
    stop = sprint["end_speed"] ** 2 / (2 * min(task.friction * G, case["brake_limit_mps2"]))
    failures = case["failures"]
    for label, run, goal in [
        ("sprint", sprint, task.max_sprint_s),
        ("turn", turn, task.max_turn_s),
    ]:
        if not run["consistent"]:
            failures.append(f"{label} incomplete or solver disagreement")
        elif goal and run["scipy_s"] > goal:
            failures.append(f"{label} time")
    if spice["status"] != "passed" and (task.require_spice or spice["status"] != "unavailable"):
        failures.append("electrical replay")
    if sprint["min_bus_v"] < task.min_bus_v:
        failures.append("battery sag")
    if sprint["peak_acceleration"] > case["acceleration_limit_mps2"]:
        failures.append("rear tip limit")
    if task.max_stop_m and stop > task.max_stop_m:
        failures.append("stopping distance")
    case.update(
        sprint=sprint,
        turn=turn,
        ngspice=spice,
        ideal_stop_m=stop,
        drive_passes=count,
        drive_trials=total,
    )

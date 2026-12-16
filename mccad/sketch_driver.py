"""Local nonlinear XY solve. Keep named design constraints separate from compiled geometry."""

import math
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from .validation import Strict

ID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
XY = Annotated[list[Annotated[float, Field(ge=-5000, le=5000)]], Field(min_length=2, max_length=2)]


class AxisLock(Strict):
    kind: Literal["x", "y"]
    point: ID
    value: float = Field(ge=-5000, le=5000)


class LengthLock(Strict):
    kind: Literal["distance"]
    first: ID
    second: ID
    value: float = Field(gt=0, le=15000)


class AlignLock(Strict):
    kind: Literal["horizontal", "vertical", "coincident"]
    first: ID
    second: ID


class PairLock(Strict):
    kind: Literal["parallel", "perpendicular", "equal"]
    first: ID
    second: ID
    third: ID
    fourth: ID


class AngleLock(Strict):
    kind: Literal["angle"]
    first: ID
    second: ID
    third: ID
    fourth: ID
    degrees: float = Field(ge=-180, le=180)


class TangentLock(Strict):
    kind: Literal["tangent"]
    center: ID
    contact: ID
    line_point: ID


class MirrorLock(Strict):
    kind: Literal["mirror_x", "mirror_y"]
    first: ID
    second: ID
    about: ID


Relation = Annotated[
    AxisLock | LengthLock | AlignLock | PairLock | AngleLock | TangentLock | MirrorLock,
    Field(discriminator="kind"),
]


class BranchLock(Strict):
    first: ID
    second: ID
    third: ID
    orientation: Literal["ccw", "cw"]


class SketchDriver(Strict):
    construction: list[ID] = Field(
        default_factory=list,
        max_length=24,
        exclude_if=lambda x: not x,
        description="Additional seeded points used in relations, excluded from the profile.",
    )
    branches: dict[ID, BranchLock] = Field(
        default_factory=dict,
        max_length=16,
        exclude_if=lambda x: not x,
        description="Required orientation of each named point triple after grid rounding. A flip or collapse blocks regeneration.",
    )
    seed_mm: dict[ID, XY] = Field(
        min_length=2,
        max_length=32,
        description="Initial XY guess for each point. Selects a local solution branch.",
    )
    constraints: dict[ID, Relation] = Field(
        min_length=1,
        max_length=128,
        description="Named driving relations. Angles are signed AB to CD. Tangent locks a radius perpendicular to the tangent line at the contact. mirror_x reflects about a horizontal through the reference point.",
    )


def residual(p, c):
    if isinstance(c, AxisLock):
        return [p[c.point][int(c.kind == "y")] - c.value]
    if isinstance(c, TangentLock):
        u = p[c.contact] - p[c.center]
        v = p[c.line_point] - p[c.contact]
    else:
        u = p[c.second] - p[c.first]
        if isinstance(c, LengthLock):
            return [math.hypot(*u) - c.value]
        if isinstance(c, AlignLock):
            return list(u) if c.kind == "coincident" else [u[int(c.kind == "horizontal")]]
        if isinstance(c, MirrorLock):
            i = int(c.kind == "mirror_x")
            return [u[1 - i], (p[c.first][i] + p[c.second][i]) / 2 - p[c.about][i]]
        v = p[c.fourth] - p[c.third]
    x, y = math.hypot(*u), math.hypot(*v)
    if min(x, y) < 1e-8:
        raise ValueError("SKETCH_DEGENERATE: supply distinct points for each constrained segment")
    cross = u[0] * v[1] - u[1] * v[0]
    dot = u @ v
    if c.kind == "equal":
        return [x - y]
    if c.kind == "angle":
        return [
            min(x, y) * math.remainder(math.atan2(cross, dot) - math.radians(c.degrees), math.tau)
        ]
    return [(cross if c.kind == "parallel" else dot) / max(x, y)]


def solve_driver(points, driver):
    points = [*points, *driver.construction]
    result = _attempt(points, driver)
    if result["conflicts"]:
        # Nonlinear fits can stick at local extrema. Only certify irreducibility
        # against this seed and tolerance, never global inconsistency.
        if len(driver.constraints) > 24 or len(points) > 12:
            result["diagnostic"] = "conflict search exceeds the small-sketch budget"
            return result
        active = dict(driver.constraints)

        def fails(relations):
            if not relations:
                return False
            trial = driver.model_copy(update={"constraints": relations})
            return bool(_attempt(points, trial)["conflicts"])

        try:
            for key in list(active):
                subset = {k: c for k, c in active.items() if k != key}
                if fails(subset):
                    active = subset
            if all(not fails({k: c for k, c in active.items() if k != key}) for key in active):
                result["irreducible_local_conflict"] = sorted(active)
        except ValueError:
            result["diagnostic"] = "degenerate subset during conflict search"
    elif driver.branches:
        failures = []
        xy = result["coordinates_mm"]
        for name, lock in driver.branches.items():
            try:
                a, b, c = (xy[k] for k in [lock.first, lock.second, lock.third])
            except KeyError as exc:
                raise ValueError("Unknown branch point") from exc
            sign = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if sign * (1 if lock.orientation == "ccw" else -1) <= 1e-9:
                failures.append(name)
        if failures:
            result.update(status="branch_violation", conflicts=failures)
    return result


def _attempt(points, driver):
    if len(set(points)) != len(points) or set(points) != set(driver.seed_mm):
        raise ValueError("Supply one seed for every point and no other seeds")
    names = []
    for name, c in driver.constraints.items():
        names.extend([name] * (2 if c.kind in ("coincident", "mirror_x", "mirror_y") else 1))

    def evaluate(vector):
        p = dict(zip(points, vector.reshape((-1, 2)), strict=True))
        try:
            return np.array([e for c in driver.constraints.values() for e in residual(p, c)])
        except KeyError as exc:
            raise ValueError(f"Unknown sketch point {exc.args[0]}") from exc

    v = np.array([driver.seed_mm[k] for k in points], dtype=float).ravel()
    step = np.eye(len(v)) * 1e-5
    for _ in range(50):
        error = evaluate(v)
        matrix = np.column_stack([(evaluate(v + h) - evaluate(v - h)) / 2e-5 for h in step])
        delta, _, rank, _ = np.linalg.lstsq(matrix, -error, rcond=1e-7)
        if max(abs(error)) < 1e-8:
            break
        for backtrack in range(12):
            test = v + delta / (2**backtrack)
            if max(abs(test)) <= 5000 and np.linalg.norm(evaluate(test)) < np.linalg.norm(error):
                v = test
                break
        else:
            break
    # Recheck the actual compiler-grid geometry. Never return a partially solved feature.
    rounded = np.round(v, 3)
    errors = np.abs(evaluate(rounded))
    conflicts = sorted({name for name, e in zip(names, errors, strict=True) if e > 0.001})
    free = len(v) - int(rank)
    return {
        "status": "unresolved" if conflicts else "underconstrained" if free else "solved",
        "degrees_of_freedom": free,
        "conflicts": conflicts,
        "max_residual_mm": float(max(errors)),
        "coordinates_mm": dict(zip(points, rounded.reshape((-1, 2)).tolist(), strict=True)),
        "basis": "Local solution from the supplied seed. Jacobian rank is local. Angular errors are arc length on the shorter segment. Rechecked to 0.001 mm after rounding.",
    }


def driven_path(path, result):
    if result["status"] != "solved":
        raise ValueError(f"SKETCH_DRIVER: {result['status']} {result['conflicts']}")
    return path | {
        "constraints": {
            f"fixed_{i}_{axis}": {"kind": axis, "point": key, "value": value}
            for i, (key, xy) in enumerate(result["coordinates_mm"].items())
            if key in path["points"]
            for axis, value in zip("xy", xy, strict=True)
        }
    }


def regenerate(graph, drivers):
    from copy import deepcopy

    out = deepcopy(graph)
    if out.get("unit") != "mm":
        raise ValueError("Driven sketches require a graph in mm")
    for key, driver in drivers.items():
        feature = out.get("features", {}).get(key)
        if (
            not isinstance(feature, dict)
            or feature.get("op") != "sketch_extrude"
            or not isinstance(feature.get("path"), dict)
        ):
            raise ValueError("Sketch driver requires a named sketch_extrude feature")
        path = feature["path"]
        if not isinstance(path.get("points"), list) or not all(
            isinstance(k, str) for k in path["points"]
        ):
            raise ValueError("Invalid sketch point names")
        feature["path"] = driven_path(path, solve_driver(path["points"], driver))
    return out


def drive_dimension(driver, name, value):
    relation = driver["constraints"].get(name)
    if not relation or relation["kind"] not in ("x", "y", "distance"):
        raise ValueError(f"SKETCH_DIMENSION: {name} is not a named driver length")
    relation["value"] = value

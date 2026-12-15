"""Isolate OCCT machining simulation and preserve its exact stock evidence."""

import sys
from math import hypot
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq

from .cam_inputs import CamSetup
from .cam_path import program_moves
from .packages import save
from .solids import extents
from .travel_check import volume

VOL_EPS = 1e-6


def box(bounds):
    sides = [hi - lo for lo, hi in zip(bounds.min_mm, bounds.max_mm, strict=True)]
    return cq.Solid.makeBox(*sides, bounds.min_mm)


def overlap(a, b):
    if not a.Solids() or not b.Solids():
        return 0.0
    first_bounds, second_bounds = extents(a), extents(b)
    if any(
        min(first_bounds[i + 3], second_bounds[i + 3]) - max(first_bounds[i], second_bounds[i])
        <= 1e-7
        for i in range(3)
    ):
        return 0.0
    return volume(a.intersect(b))


def clearance_lower_bound(a, b, required):
    first, second = extents(a), extents(b)
    box_bound = hypot(
        *(max(first[i] - second[i + 3], second[i] - first[i + 3], 0) for i in range(3))
    )
    return box_bound if box_bound >= required else a.distance(b)


def swept(move, radius, lift, length):
    """Sweep an axial straight cylinder through a vertical or horizontal move."""
    x, y, z0 = move["from_mm"]
    end_x, end_y, z1 = move["to_mm"]
    dx, dy = end_x - x, end_y - y
    bottom = min(z0, z1) + lift
    if dx == dy == 0:
        return cq.Solid.makeCylinder(radius, length + abs(z1 - z0), (x, y, bottom))
    if z0 != z1:
        raise ValueError("The milling profile supports only vertical or horizontal moves")
    step = (dx**2 + dy**2) ** 0.5
    tangent_x, tangent_y = dx * radius / step, dy * radius / step
    normal_x, normal_y = -tangent_y, tangent_x
    return (
        cq.Workplane("XY", origin=(0, 0, bottom))
        .moveTo(x + normal_x, y + normal_y)
        .lineTo(end_x + normal_x, end_y + normal_y)
        .threePointArc((end_x + tangent_x, end_y + tangent_y), (end_x - normal_x, end_y - normal_y))
        .lineTo(x - normal_x, y - normal_y)
        .threePointArc((x - tangent_x, y - tangent_y), (x + normal_x, y + normal_y))
        .close()
        .extrude(length)
        .val()
    )


def checked_part(path):
    shapes = cq.importers.importStep(str(path)).solids().vals()
    if len(shapes) != 1 or not shapes[0].isValid():
        raise ValueError("CAM requires one closed valid target solid")
    return shapes[0]


def viewer(root, stock, fixtures):
    from .assembly_assets import glb
    from .exchange import audit, collect_rows

    shapes = {"stock": stock, **{"fixture_" + key: value for key, value in fixtures.items()}}
    entries = [
        (key, i, [key], cq.Location(), shape)
        for i, (key, shape) in enumerate(shapes.items())
        if shape.Solids()
    ]
    with TemporaryDirectory(dir=root) as temp:
        cache = Path(temp)
        definitions, instances = collect_rows(entries, cache)
        for i, meta in enumerate(definitions.values()):
            meta["rgba"] = (
                [0.23, 0.59, 0.68, 1] if i == 0 and stock.Solids() else [0.4, 0.47, 0.54, 1]
            )
        audit(cache, definitions, instances)
        glb(cache, {"definitions": definitions, "instances": instances}, root / "assembly.glb")


def prepare(root, setup):
    pinned = root / "source"
    if setup.source.kind == "native":
        target = checked_part(pinned / f"part-{setup.part}.step")
    else:
        from .cad_reopen import reopen_exchange

        parts, _, _ = reopen_exchange(pinned)
        target = parts[setup.part]
        if target.ShapeType() != "Solid" or not target.isValid():
            raise ValueError("CAM requires a valid STEP solid occurrence")
    target = target.translate(setup.part_offset_mm)
    path = root / "cam-target.step"
    cq.exporters.export(target, str(path))
    reopened = checked_part(path)
    if (
        max(abs(a - b) for a, b in zip(extents(target), extents(reopened), strict=True)) > 1e-6
        or abs(volume(target) - volume(reopened)) > VOL_EPS
    ):
        raise ValueError("Target changed during STEP staging")
    save(
        root,
        "cam-geometry.json",
        {"bounds_mm": list(extents(reopened)), "volume_mm3": volume(reopened)},
    )
    viewer(root, box(setup.stock), {row.id: box(row) for row in setup.fixtures})


def machine_point(point, setup):
    origin = setup.machine.g54_machine_mm
    return [
        point[0] + origin[0],
        point[1] + origin[1],
        point[2] + origin[2] + setup.tool.tool_table_z_mm,
    ]


def report_issue(code, move=None, **detail):
    return {
        "code": code,
        **({"move": move["index"], "operation": move["operation"]} if move else {}),
        **detail,
    }


def check_world(setup, target, stock, fixtures, moves):
    problems = []
    outside = volume(target.cut(stock))
    if outside > VOL_EPS:
        problems.append(report_issue("TARGET_OUTSIDE_STOCK", volume_mm3=outside))
    touching = []
    for key, holding in fixtures.items():
        shared_volume = overlap(stock, holding)
        if shared_volume > VOL_EPS:
            problems.append(
                report_issue("FIXTURE_INTERSECTS_STOCK", fixture=key, volume_mm3=shared_volume)
            )
        if stock.distance(holding) <= 1e-6:
            touching.append(key)
    if not touching:
        problems.append(report_issue("FIXTURES_DO_NOT_TOUCH_STOCK"))
    points = [machine_point(setup.start_mm, setup)]
    points.extend(machine_point(move["to_mm"], setup) for move in moves)
    low, high = setup.machine.travel.min_mm, setup.machine.travel.max_mm
    for i, point in enumerate(points):
        if any(not (a <= x <= b) for a, x, b in zip(low, point, high, strict=True)):
            problems.append(
                report_issue("AXIS_TRAVEL_EXCEEDED", moves[i - 1] if i else None, machine_mm=point)
            )
            break
    travel = [[min(p[axis] for p in points), max(p[axis] for p in points)] for axis in range(3)]
    return problems, touching, travel


def simulate(root, setup, *, incoming=None, final=True):
    target = checked_part(root / "cam-target.step")
    stock = box(setup.stock) if incoming is None else incoming[0]
    fixtures = {row.id: box(row) for row in setup.fixtures}
    moves = program_moves(setup)
    issues, touching, travel = check_world(setup, target, stock, fixtures, moves)
    tool = setup.tool
    radius = tool.diameter_mm / 2
    stack = [
        ("holder", tool.holder_diameter_mm / 2, tool.stickout_mm, tool.holder_length_mm),
    ]
    if tool.stickout_mm > tool.flute_length_mm:
        stack.append(
            (
                "shank",
                tool.shank_diameter_mm / 2,
                tool.flute_length_mm,
                tool.stickout_mm - tool.flute_length_mm,
            )
        )
    nominal, best, worst = incoming if incoming is not None else (stock, stock, stock)
    # Recheck the largest possible blank against all clamps and require contact
    # even on the smallest possible remaining blank.
    if incoming is not None:
        for key, fixture in fixtures.items():
            if overlap(worst, fixture) > VOL_EPS and overlap(stock, fixture) <= VOL_EPS:
                issues.append(report_issue("FIXTURE_INTERSECTS_STOCK_BOUND", fixture=key))
        if touching and any(best.distance(fixtures[k]) > 1e-6 for k in touching):
            issues.append(report_issue("WORKHOLDING_CONTACT_UNCERTAIN"))
    bounded = bool(
        tool.runout_mm or incoming is not None and (best is not nominal or worst is not nominal)
    )
    trace = []
    min_fixture_clearance = None
    if not issues:
        for move in moves:
            cutting = move["mode"] != "rapid"
            cutter = swept(move, radius, 0, tool.flute_length_mm)
            expanded = (
                swept(move, radius + tool.runout_mm, 0, tool.flute_length_mm)
                if tool.runout_mm
                else cutter
            )
            envelopes = [("cutter", expanded)]
            envelopes.extend(
                (name, swept(move, r + tool.runout_mm, lift, length))
                for name, r, lift, length in stack
            )
            for component, swept_volume in envelopes:
                for name, fixture in fixtures.items():
                    hit = overlap(swept_volume, fixture)
                    if hit > VOL_EPS:
                        min_fixture_clearance = 0
                        issues.append(
                            report_issue(
                                "TOOL_FIXTURE_COLLISION",
                                move,
                                component=component,
                                fixture=name,
                                volume_mm3=hit,
                            )
                        )
                    else:
                        gap = clearance_lower_bound(
                            swept_volume, fixture, setup.fixture_clearance_mm
                        )
                        min_fixture_clearance = (
                            gap
                            if min_fixture_clearance is None
                            else min(gap, min_fixture_clearance)
                        )
                        if gap + 1e-7 < setup.fixture_clearance_mm:
                            issues.append(
                                report_issue(
                                    "TOOL_FIXTURE_CLEARANCE",
                                    move,
                                    component=component,
                                    fixture=name,
                                    clearance_mm=gap,
                                    required_mm=setup.fixture_clearance_mm,
                                )
                            )
                if component != "cutter" or not cutting:
                    # The nominal cutter may retract through its own previously cut track.
                    probe = cutter if component == "cutter" else swept_volume
                    hit = overlap(probe, nominal if component == "cutter" else worst)
                    if hit > VOL_EPS:
                        issues.append(
                            report_issue(
                                "RAPID_STOCK_COLLISION"
                                if component == "cutter"
                                else "TOOL_BODY_STOCK_COLLISION",
                                move,
                                component=component,
                                volume_mm3=hit,
                            )
                        )
            if issues:
                break
            before = volume(nominal)
            if cutting and overlap(nominal, cutter) > VOL_EPS:
                nominal = nominal.cut(cutter)
            if cutting and bounded:
                reduced = (
                    swept(move, radius - tool.runout_mm, 0, tool.flute_length_mm)
                    if tool.runout_mm
                    else cutter
                )
                if overlap(best, expanded) > VOL_EPS:
                    best = best.cut(expanded)
                if overlap(worst, reduced) > VOL_EPS:
                    worst = worst.cut(reduced)
            trace.append({"move": move["index"], "removed_mm3": max(0, before - volume(nominal))})
    if not bounded:
        best = worst = nominal
    residual = volume(worst.cut(target))
    gouge = volume(target.cut(best))
    if final and len(trace) == len(moves) and residual > setup.max_residual_mm3 + VOL_EPS:
        issues.append(
            report_issue(
                "EXCESS_UNCUT_STOCK", volume_mm3=residual, limit_mm3=setup.max_residual_mm3
            )
        )
    if len(trace) == len(moves) and gouge > setup.max_gouge_mm3 + VOL_EPS:
        issues.append(
            report_issue("TARGET_GOUGED", volume_mm3=gouge, limit_mm3=setup.max_gouge_mm3)
        )
    remaining_volume = volume(nominal)
    if remaining_volume > VOL_EPS:
        stock_path = root / "cam-remaining.step"
        cq.exporters.export(nominal, str(stock_path))
        renewed = cq.importers.importStep(str(stock_path)).val()
        if abs(volume(renewed) - remaining_volume) > VOL_EPS:
            issues.append(report_issue("REMAINING_STOCK_STEP_CHANGED"))
    viewer(root, nominal, fixtures)
    save(root, "cam-path.json", {"moves": moves, "units": "mm", "trace": trace})
    save(
        root,
        "cam-simulation.json",
        {
            "status": "blocked" if issues else "passed",
            "issues": issues,
            "workholding_contacts": touching,
            "fixture_clearance_lower_bound_mm": min_fixture_clearance,
            "required_fixture_clearance_mm": setup.fixture_clearance_mm,
            "machine_axis_envelopes_mm": travel,
            "moves": len(moves),
            "simulated_moves": len(trace),
            "stock_volume_mm3": volume(stock),
            "target_volume_mm3": volume(target),
            "removed_nominal_mm3": volume(stock) - remaining_volume,
            "uncut_upper_mm3": residual,
            "gouge_upper_mm3": gouge,
            "runout_mm": tool.runout_mm,
            "basis": "Rigid three-axis sweeps. Cutter rapid uses nominal stock; tool bodies check the upper stock bound.",
        },
    )
    return nominal, best, worst


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    setup = CamSetup.model_validate_json((directory / "cam-setup.json").read_text())
    if sys.argv[2] == "prepare":
        prepare(directory, setup)
    else:
        simulate(directory, setup)

"""Construct and reopen a routed assembly. Runs only in a geometry worker."""

import csv
import json
import math
import sys
from pathlib import Path

import cadquery as cq

from .cam_geometry import overlap
from .harness_geometry import make_route
from .harness_tree import Feed, HarnessTree, solve_distribution
from .packages import save, sha
from .pcb_geometry import deliver
from .solids import location
from .travel import Motion
from .travel_check import check_pairs, reopen, transform
from .wiring_spec import WiringPlan


def endpoint(port, plan):
    pose = plan["placements"][port.occurrence]

    def placed(coords):
        return cq.Vertex.makeVertex(*coords).moved(location(pose)).Center()

    return placed(port.point_mm), (placed(port.outward) - placed([0, 0, 0])).normalized()


def route_harness(root, spec, plan, objects, *, prefix="", details=True):
    problems = []

    def failed(code, targets, **detail):
        problems.append({"code": code, "targets": targets, **detail})

    targets = {t.occurrence for t in spec.terminals.values()}
    if spec.travel:
        targets.update(spec.travel.moving)
    missing = sorted(targets - objects.keys())
    if missing:
        failed("missing_occurrence", missing)
    if len(objects) * len(spec.branches) > 2048:
        raise ValueError("Select a harness with no more than 2048 branch to part comparisons")
    cables = {}
    results = {}
    feeds = []
    lengths = {}
    for key, b in spec.branches.items():
        a, z = spec.terminals[b.start], spec.terminals[b.end]
        pair = [a.occurrence, z.occurrence]
        needed = {a.supply_pin: z.supply_pin, a.return_pin: z.return_pin}
        if b.pin_map != needed:
            failed("pin_mapping", pair, branch=key, required=needed, supplied=b.pin_map)
        if b.bend_radius_mm < b.minimum_bend_mm:
            failed(
                "bend_limit",
                pair,
                branch=key,
                actual_mm=b.bend_radius_mm,
                minimum_mm=b.minimum_bend_mm,
            )
        if missing:
            continue
        name = "wire_" + key
        if name in objects:
            raise ValueError("Cable ID conflicts with a CAD occurrence")
        start, d1 = endpoint(a, plan)
        end, d2 = endpoint(z, plan)
        for p, axis, owner in ((start, d1, a.occurrence), (end, d2, z.occurrence)):
            shape = objects[owner]
            gap = shape.distance(cq.Vertex.makeVertex(*p.toTuple()))
            # Shape distance can report zero for points in the interior of a solid.
            if (
                gap > 1e-5
                or not shape.isInside((p - axis * 0.001).toTuple())
                or shape.isInside((p + axis * 0.001).toTuple())
            ):
                failed("terminal_off_surface", [owner], branch=key, point_mm=list(p.toTuple()))
        points = [start, *[cq.Vector(*v) for v in b.via_mm], end]
        try:
            center, body, bends = make_route(points, d1, -d2, b.bend_radius_mm, b.bundle_od_mm)
        except (ArithmeticError, ValueError, RuntimeError) as err:
            failed("bend_geometry", pair, branch=key, reason=str(err)[:220])
            continue
        for target, part in {**objects, **cables}.items():
            distance = body.distance(part)
            common = overlap(body, part) if distance < 1e-6 else 0
            if (
                not math.isfinite(distance)
                or common > 1e-6
                or (target not in pair and distance + 1e-7 < spec.clearance_mm)
            ):
                failed(
                    "wire_interference",
                    [target, name],
                    branch=key,
                    gap_mm=distance,
                    overlap_mm3=common,
                )
        cables[name] = body
        lengths[z.occurrence] = center.Length()
        coords = [list(p.toTuple()) for p in points]
        feed = Feed(
            parent=a.occurrence,
            device=z.occurrence,
            route_mm=coords,
            **b.model_dump(
                include={
                    "slack_mm",
                    "conductor_mohm_per_m",
                    "contacts_loop_mohm",
                    "ampacity_a",
                    "protection_a",
                    "local_load_a",
                    "min_v",
                }
            ),
        )
        feeds.append(feed)
        results[key] = {
            "from": b.start,
            "to": b.end,
            "device": z.occurrence,
            "points_mm": coords,
            "length_mm": center.Length(),
            "bends": bends,
        }
    power = None
    schedule = []
    if len(feeds) == len(spec.branches):
        power = solve_distribution(
            HarnessTree(
                source=spec.source,
                source_v=spec.source_v,
                source_limit_a=spec.source_limit_a,
                feeds=feeds,
            ),
            lengths,
        )
        power["scope"] = (
            "Steady state, measured tangent route lengths plus declared slack. No fault, trip timing or thermal qualification."
        )
        for error in power["checks_failed"]:
            failed(error["reason"], [error["device"]])
        rows = {r["device"]: r for r in power["schedule"]}
        for key, b in spec.branches.items():
            a, z = spec.terminals[b.start], spec.terminals[b.end]
            item = rows[z.occurrence]
            for role in ("supply", "return"):
                pin = a.supply_pin if role == "supply" else a.return_pin
                schedule.append(
                    {
                        "branch": key,
                        "conductor": role,
                        "from_terminal": b.start,
                        "from_pin": pin,
                        "to_terminal": b.end,
                        "to_pin": b.pin_map.get(pin, ""),
                        "route_mm": lengths[z.occurrence],
                        "slack_mm": b.slack_mm,
                        "cut_mm": item["pair_cut_each_mm"],
                        "current_a": item["current_a"],
                        "load_v": item["voltage_v"],
                    }
                )
    travel = None
    scene = objects | cables
    kinds = {k: ("cable" if k in cables else "mechanical") for k in scene}
    if spec.travel and not missing and len(cables) == len(spec.branches):
        move = spec.travel
        joint = {"kind": move.kind, "axis": move.axis}
        if move.kind == "hinge":
            joint.update(travel_deg=move.travel, pivot_mm=move.pivot_mm)
        else:
            joint["travel_mm"] = move.travel
        case = Motion(moving=move.moving, joint=joint, clearance_mm=spec.clearance_mm)
        # Only the tool-to-wire sweep is in scope. Mechanical joints can intentionally touch.
        selected = {k: objects[k] for k in move.moving}
        travel = check_pairs(selected | cables, move.moving, case, budget=2048)
        if travel["status"] != "clear":
            witness = travel["witness"]
            failed("travel_" + travel["status"], witness["pair"], witness=witness)
            if details and "at" in witness:
                posed = {
                    k: transform(o, case.joint, witness["at"] / move.travel)
                    for k, o in selected.items()
                }
                deliver(root, scene | posed, kinds, basename=prefix + "travel-witness")
    ok = not problems
    summary = {
        "passed": ok,
        "branches": len(spec.branches),
        "swept": len(cables),
        "issues": len(problems),
        "travel": travel["status"] if travel else "not_checked",
        "conductor_mm": power["total_conductor_mm"] if power else None,
        "loss_w": power["loss_w"] if power else None,
    }
    report = {
        "summary": summary,
        "issues": problems,
        "routes": results,
        "power": power,
        "travel": travel,
        "spec": spec.model_dump(),
        "assembly_sha256": sha(root / "assembly.step"),
        "scope": "Stationary bundles and local terminal centers. Travel checks moving equipment against the cables only. Slack is in the cut list, not modeled in space. Review pin labels, contact data, service loops and actual hardware.",
    }
    if details and cables:
        deliver(root, scene, kinds, basename=prefix + "wired")
        report["wired_sha256"] = sha(root / (prefix + "wired.step"))
    if schedule:
        with (root / (prefix + "wire-cut.csv")).open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["status", *schedule[0]])
            writer.writeheader()
            for row in schedule:
                writer.writerow({"status": "review" if ok else "blocked", **row})
    save(root, prefix + "wiring.json", report)
    return report


if __name__ == "__main__":
    root = Path(sys.argv[1])
    plan = json.loads((root / "plan.json").read_text())
    _, objects = reopen(root, plan)
    route_harness(
        root,
        WiringPlan.model_validate_json((root / "harness-request.json").read_bytes()),
        plan,
        objects,
        prefix="trial-",
    )

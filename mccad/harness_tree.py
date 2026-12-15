"""Radial power distribution with explicit paired supply and return conductors."""

import math
from typing import Annotated

from pydantic import Field

from .circuit_review import Point
from .validation import Strict

DeviceID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
Rating = Annotated[float, Field(gt=0, le=1e5)]


class Feed(Strict):
    parent: DeviceID
    device: DeviceID
    route_mm: list[Point] = Field(
        min_length=2,
        max_length=128,
        description="Waypoints from the source connector to the load connector. Both conductors follow this path.",
    )
    slack_mm: float = Field(default=0, ge=0, le=10000)
    conductor_mohm_per_m: Rating
    contacts_loop_mohm: float = Field(ge=0, le=1e6)
    ampacity_a: Rating
    protection_a: Rating
    local_load_a: float = Field(ge=0, le=1e5)
    min_v: Rating


class HarnessTree(Strict):
    source: DeviceID
    source_v: Rating
    source_limit_a: Rating
    feeds: list[Feed] = Field(min_length=1, max_length=256)


def harness_tree_solve(request: HarnessTree) -> dict[str, object]:
    """Check a rooted DC distribution tree with named branches, 3D wire lengths, downstream currents and user-supplied limits. All resistances and ratings must be supplied."""
    return solve_distribution(request)


def solve_distribution(request, measured_lengths=None):
    """Use tangent centerline lengths when supplied by the CAD worker."""
    edges = {e.device: e for e in request.feeds}
    if len(edges) != len(request.feeds) or request.source in edges:
        raise ValueError("Each non-source device requires one incoming feed")
    children = {k: [] for k in [request.source, *edges]}
    for edge in request.feeds:
        if edge.parent not in children:
            raise ValueError("Unknown upstream feed " + edge.parent)
        children[edge.parent].append(edge.device)
    order = [request.source]
    for k in order:
        order.extend(children[k])
    if len(order) != len(edges) + 1:
        raise ValueError("Disconnected cycle in power tree")
    amps = {}
    for k in reversed(order):
        amps[k] = sum(amps[name] for name in children[k]) + (
            edges[k].local_load_a if k in edges else 0
        )
    volts = {request.source: request.source_v}
    rows = []
    issues = []
    if amps[request.source] > request.source_limit_a:
        issues.append({"device": request.source, "reason": "supply_current"})
    for k in order[1:]:
        f = edges[k]
        run = sum(math.dist(a, b) for a, b in zip(f.route_mm[:-1], f.route_mm[1:], strict=True))
        if measured_lengths is not None:
            run = measured_lengths[k]
        if run == 0:
            raise ValueError("Specify a nonzero cable route")
        length = run + f.slack_mm
        loop = 2 * length / 1000 * f.conductor_mohm_per_m + f.contacts_loop_mohm
        drop = amps[k] * loop / 1000
        volts[k] = volts[f.parent] - drop
        for reason, bad in [
            ("low_voltage", volts[k] < f.min_v),
            ("ampacity", amps[k] > f.ampacity_a),
            ("protection_current", amps[k] > f.protection_a),
            ("protection_exceeds_ampacity", f.protection_a > f.ampacity_a),
        ]:
            if bad:
                issues.append({"device": k, "reason": reason})
        rows.append(
            {
                "parent": f.parent,
                "device": k,
                "pair_cut_each_mm": length,
                "current_a": amps[k],
                "loop_mohm": loop,
                "loss_w": amps[k] * drop,
                "drop_v": drop,
                "voltage_v": volts[k],
                "margin_v": volts[k] - f.min_v,
            }
        )
    return {
        "status": "failed" if issues else "passed",
        "checks_failed": issues,
        "schedule": rows,
        "total_current_a": amps[request.source],
        "loss_w": sum(x["loss_w"] for x in rows),
        "total_conductor_mm": 2 * sum(x["pair_cut_each_mm"] for x in rows),
        "scope": "Steady constant-current screening. Paired equal-length conductors with explicit contacts. Routes are supplied, not collision checked. No startup, fault, trip timing or thermal qualification.",
    }

"""Conservative STEP layout screens. Only the separate CAD verifier can commit a move."""

import math
import uuid


def explore(moving, fixed, axes, request):
    """Translate one rigid envelope on a 21x21 grid, keeping the center for comparison."""
    import numpy as np

    if not fixed or not moving:
        raise ValueError("Select a part or subgroup with at least one other part in the assembly.")
    if not axes:
        raise ValueError("Choose XY, XZ or YZ for the study.")
    boxes = np.asarray(list(fixed.values()), dtype=float)
    lower = boxes[:, :3] - moving[3:]
    upper = moving[:3] - boxes[:, 3:]

    def score(i, j):
        delta = [0.0] * 3
        for axis, index in zip(axes[:2], [i, j], strict=True):
            delta[axis] = round(request.range_mm * index / 10, 6)
        distances = np.maximum(lower - delta, upper + delta)
        conflicts = int(np.count_nonzero(np.all(distances < 0, axis=1)))
        gaps = np.maximum(0.0, distances)
        gap = math.sqrt(float(np.min(np.einsum("ij,ij->i", gaps, gaps))))
        return {
            "delta": delta,
            "gap": gap,
            "overlaps": conflicts,
            "meets": not conflicts and gap >= request.gap_mm,
            "distance": math.hypot(*delta),
        }

    options = [score(i, j) for i in range(-10, 11) for j in range(-10, 11) if i or j]
    # Prefer the least disruption once the requested gap is met. If none qualify,
    # separate conflicts from near misses, then minimize the gap shortfall.
    options.sort(
        key=lambda x: (
            x["overlaps"],
            max(request.gap_mm - x["gap"], 0),
            x["distance"],
            -x["gap"],
            x["delta"],
        )
    )
    return {
        "method": "rigid_group_aabb_grid",
        "target": request.target,
        "revision": request.revision,
        "view": request.view,
        "range_mm": request.range_mm,
        "gap_mm": request.gap_mm,
        "baseline": score(0, 0),
        "qualified": sum(x["meets"] for x in options),
        "options": [dict(x, id=i) for i, x in enumerate(options, 1)],
    }


def sweep(moving, fixed, draft):
    """Intersect the per-axis contact intervals over continuous linear travel."""
    contacts = []
    for key, box in fixed.items():
        start, end = 0.0, 1.0
        for i, speed in enumerate(draft["delta"]):
            lo, hi = box[i] - moving[i + 3], box[i + 3] - moving[i]
            if speed == 0:
                if lo > 0 or hi < 0:
                    break
            else:
                times = lo / speed, hi / speed
                start, end = max(start, min(times)), min(end, max(times))
                if start > end:
                    break
        else:
            contacts.append({"id": key, "enter": start, "leave": end})
    contacts.sort(key=lambda x: (x["enter"], x["id"]))
    return {
        "method": "linear_swept_aabb",
        "token": draft["id"],
        "distance": draft["distance"],
        "tested": len(fixed),
        "contacts": contacts,
    }


def connect(wires, valid, cmd):
    if cmd.op == "unwire":
        if not any(w["id"] == cmd.token for w in wires):
            raise ValueError("Unknown wire.")
        wires[:] = [w for w in wires if w["id"] != cmd.token]
        return
    if cmd.target == cmd.sink or not {cmd.target, cmd.sink} <= valid:
        raise ValueError("Choose two different part instances.")
    label = cmd.label.strip() or "Wire"
    if any(
        {w["source"], w["sink"]} == {cmd.target, cmd.sink} and w["name"] == label for w in wires
    ):
        raise ValueError("That connection exists. Use another name for a separate wire.")
    if len(wires) >= 500:
        raise ValueError("This placement plan supports up to 500 connections.")
    wires.append({"id": uuid.uuid4().hex, "source": cmd.target, "sink": cmd.sink, "name": label})

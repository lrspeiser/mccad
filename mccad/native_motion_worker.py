"""Check continuous piecewise-linear native mate travel on reopened STEP solids."""

import json
import math
import subprocess
import sys
from collections import deque
from contextlib import contextmanager
from functools import lru_cache
from itertools import pairwise, product, takewhile
from pathlib import Path

import cadquery as cq

from .packages import save, sha
from .revisions import model_binary
from .solids import collisions, extents, location, readback
from .travel_check import EPS, reopen


@contextmanager
def sampler(model):
    with subprocess.Popen(
        [str(model_binary()), "--motion-poses"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={},
    ) as process:

        def ask(value, key):
            process.stdin.write(json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            if not line:
                raise RuntimeError("Native motion compiler closed its output")
            data = json.loads(line)
            if key not in data:
                raise ValueError(data.get("error", "Invalid native motion response"))
            return data[key]

        try:
            ask(model, "ready")
            yield lambda coordinates: ask(coordinates, "poses")
        finally:
            process.stdin.close()
            if process.poll() is None:
                process.terminate()


def limits(plan, case, parts):
    """Bound per-segment displacement of any point on each occurrence after a joint."""
    graph = plan["model"]
    joints = plan["kinematics"]["joints"]
    tracks = {(row["mate"], row["axis"]): row["values"] for row in case["tracks"]}
    positions = {
        key: {
            c["axis"]: tracks.get((key, c["axis"]), [c["value"]] * len(case["times_s"]))
            for c in joint["coordinates"]
        }
        for key, joint in joints.items()
    }

    def joint_translation(axes, index):
        return tuple(axes[axis][index] if axis in axes else 0 for axis in ("x", "y", "axial"))

    def connector_radius(endpoint):
        occurrence = graph["occurrences"][endpoint["occurrence"]]
        return math.hypot(
            *graph["parts"][occurrence["part"]]["connectors"][endpoint["connector"]]["origin"]
        )

    arms = {
        key: (connector_radius(mate["parent"]), connector_radius(mate["child"]))
        for key, mate in graph["mates"].items()
    }
    radii = {}
    for key, shape in parts.items():
        bounds = extents(shape)
        radii[key] = max(
            math.hypot(*corner) for corner in product(*zip(bounds[:3], bounds[3:], strict=True))
        )

    for i in range(len(case["times_s"]) - 1):
        joint_span = {}
        for name, axes in positions.items():
            first, last = [joint_translation(axes, index) for index in (i, i + 1)]
            spin = (
                abs(math.radians(axes["angle"][i + 1] - axes["angle"][i])) if "angle" in axes else 0
            )
            joint_span[name] = (
                math.dist(first, last),
                spin,
                max(math.hypot(*first), math.hypot(*last)),
            )
        rates = {}
        for name, chain in case["paths"].items():
            radius = radii[graph["occurrences"][name]["part"]]
            rates[name] = {}
            for mate in reversed(chain):
                parent, child = arms[mate]
                translation, angular, spread = joint_span[mate]
                radius += child
                rates[name][mate] = translation + angular * radius
                radius += parent + spread
        yield rates


def prove(case, speeds, sample, measure):
    """Certify all pair and interval combinations or provide a counterexample."""
    times = case["times_s"]
    pairs = [row | {"certified_intervals": []} for row in case["pairs"]]
    queue = deque()
    for index, pair in enumerate(pairs):
        first, second = pair["occurrences"]
        chain_a, chain_b = case["paths"][first], case["paths"][second]
        shared = sum(
            1 for _ in takewhile(lambda edges: edges[0] == edges[1], zip(chain_a, chain_b))
        )
        for segment, rates in enumerate(speeds):
            speed = sum(rates[first][mate] for mate in chain_a[shared:]) + sum(
                rates[second][mate] for mate in chain_b[shared:]
            )
            queue.append((index, segment, 0.0, 1.0, speed))
    tightest = witness = unresolved = None
    count = 0
    while queue:
        index, segment, start, end, speed = interval = queue.popleft()
        first, last = times[segment : segment + 2]
        if count == case["query_budget"]:
            queue.appendleft(interval)
            break
        middle = (start + end) / 2
        at = first + (last - first) * middle
        pair = pairs[index]
        objects = measure(at, pair["occurrences"])
        left, right = objects.values()
        distance = left.distance(right)
        if not math.isfinite(distance) or distance < 0:
            raise RuntimeError("CAD kernel returned an invalid clearance")
        count += 1
        observation = {
            "occurrences": pair["occurrences"],
            "at_s": at,
            "distance_mm": distance,
            "minimum_mm": pair["minimum_mm"],
        }
        if tightest is None or distance < tightest["distance_mm"]:
            tightest = observation
        if distance + EPS < pair["minimum_mm"]:
            overlap = collisions(objects)
            witness = observation | {
                "common_volume_mm3": overlap[0]["volume_mm3"] if overlap else 0.0,
                "coordinates": sample(at)["coordinates"],
            }
            break
        lower = max(0, distance - speed * (end - start) / 2 - EPS)
        if lower >= pair["minimum_mm"]:
            pair["certified_intervals"].append(
                {
                    "start_s": first + (last - first) * start,
                    "end_s": first + (last - first) * end,
                    "lower_gap_mm": lower,
                }
            )
        elif end - start <= 2**-24:
            unresolved = {
                "occurrences": pair["occurrences"],
                "segment": segment,
                "fraction": [start, end],
            }
            break
        else:
            queue.append((index, segment, start, middle, speed))
            queue.append((index, segment, middle, end, speed))
    if queue and not (witness or unresolved):
        index, segment, start, end, _ = queue[0]
        unresolved = {
            "occurrences": pairs[index]["occurrences"],
            "segment": segment,
            "fraction": [start, end],
        }
    status = "blocked" if witness else "unresolved" if unresolved else "clear"
    lower = None
    if status == "clear":
        lower = min(row["lower_gap_mm"] for pair in pairs for row in pair["certified_intervals"])
    return {
        "revision": case["revision"],
        "status": status,
        "pair_count": len(pairs),
        "query_count": count,
        "pair_scope": case["pair_scope"],
        "witness": witness,
        "unresolved_interval": unresolved,
        "tightest_sample": tightest,
        "certified_lower_gap_mm": lower,
        "pair_results": pairs,
        "method": "OCCT solid distance with conservative rigid-motion interval bounds",
        "numerical_guard_mm": EPS,
    }


def run(root):
    plan = json.loads((root / "plan.json").read_text())
    case = json.loads((root / "motion-case.json").read_text())
    parts, _ = reopen(root, plan)
    occurrences = plan["model"]["occurrences"]
    times = case["times_s"]
    with sampler(plan["model"]) as solve:

        @lru_cache(maxsize=96)
        def sample(at):
            segment = next(i for i, end in enumerate(times[1:]) if at <= end)
            start, end = times[segment : segment + 2]
            fraction = (at - start) / (end - start)
            coordinates = {}
            for track in case["tracks"]:
                a, b = track["values"][segment : segment + 2]
                value = a if fraction == 0 else b if fraction == 1 else a + fraction * (b - a)
                coordinates.setdefault(track["mate"], {})[track["axis"]] = value
            return {"at_s": at, "coordinates": coordinates, "poses": solve(coordinates)}

        @lru_cache(maxsize=384)
        def solid(at, name):
            return parts[occurrences[name]["part"]].moved(location(sample(at)["poses"][name]))

        def measure(at, names):
            return {name: solid(at, name) for name in names}

        report = prove(case, list(limits(plan, case, parts)), sample, measure)
        key = report["witness"] or report["tightest_sample"]
        frame_times = set(times)
        for start, end in pairwise(times):
            frame_times.update(start + (end - start) * n / 16 for n in range(1, 16))
        if key:
            frame_times.add(key["at_s"])
        frames = [sample(at) for at in sorted(frame_times)]
        save(root, "motion-frames.json", {"frames": frames, "highlight": report["witness"]})
        for label, at in (("motion-end.step", times[-1]), ("motion-witness.step", key["at_s"])):
            assembly = cq.Assembly(name="native_motion")
            objects = measure(at, occurrences)
            for name, shape in objects.items():
                assembly.add(shape, name=name)
            assembly.export(str(root / label))
            readback(root / label, objects)
            report.setdefault("step_poses", []).append(
                {"file": label, "at_s": at, "sha256": sha(root / label)}
            )
    save(root, "motion.json", report)


if __name__ == "__main__":
    run(Path(sys.argv[1]))

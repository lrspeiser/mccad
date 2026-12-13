"""Plan and run a bounded clearance study on an immutable native assembly."""

import json
from itertools import combinations, pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field, model_validator

from .api import outputs, worker
from .native_assembly import Pair
from .packages import build_record, publish, save, verified_record
from .revisions import FeatureID, Materialize
from .validation import Strict


class Track(Strict):
    mate: FeatureID
    axis: Literal["angle", "axial", "x", "y"]
    values: list[float] = Field(min_length=2, max_length=16)


class MotionCase(Materialize):
    times_s: list[float] = Field(min_length=2, max_length=16)
    tracks: list[Track] = Field(min_length=1, max_length=16)
    pairs: list[Pair] = Field(default_factory=list, max_length=256)
    clearance_mm: float = Field(default=0.25, gt=0, le=5000)
    query_budget: int = Field(default=4096, ge=1, le=8192)

    @model_validator(mode="after")
    def check_path(self):
        if (
            self.times_s[0] != 0
            or self.times_s[-1] > 600
            or any(end - start < 1e-6 for start, end in pairwise(self.times_s))
        ):
            raise ValueError("Times must start at zero, increase by at least 1 µs and end by 600 s")
        axes = {(track.mate, track.axis) for track in self.tracks}
        if len(axes) != len(self.tracks):
            raise ValueError("Use only one track per joint coordinate")
        if any(len(track.values) != len(self.times_s) for track in self.tracks):
            raise ValueError("Every track needs one value per time")
        if any(pair.minimum_mm <= 0 for pair in self.pairs):
            raise ValueError("Motion pairs require positive minimum_mm")
        if len({frozenset((pair.first, pair.second)) for pair in self.pairs}) != len(self.pairs):
            raise ValueError("Repeat each occurrence pair only once")
        if not any(len(set(track.values)) > 1 for track in self.tracks):
            raise ValueError("At least one coordinate must change")
        return self


def resolve(request, plan):
    graph = plan["model"]
    joints = plan.get("kinematics", {}).get("joints", {})
    tracked = {track.mate for track in request.tracks if len(set(track.values)) > 1}
    tracks = []
    for track in request.tracks:
        joint = joints.get(track.mate, {})
        axes = {coordinate["axis"]: coordinate for coordinate in joint.get("coordinates", [])}
        if track.axis not in axes:
            raise ValueError(f"Unknown joint coordinate: {track.mate}/{track.axis}")
        coordinate = axes[track.axis]
        maximum = 360 if coordinate["unit"] == "deg" else 5000
        lo, hi = coordinate.get("limits", [-maximum, maximum])
        if any(not lo <= value <= hi for value in track.values):
            raise ValueError(f"Joint limit for {track.mate}/{track.axis}: [{lo}, {hi}]")
        tracks.append(track.model_dump() | {"unit": coordinate["unit"]})

    driving = {v["child"]: k for k, v in joints.items() if not v["check_only"]}
    paths = {}
    for name in graph["occurrences"]:
        chain = []
        node = name
        while node in driving:
            mate = driving[node]
            chain.append(mate)
            node = joints[mate]["parent"]
        paths[name] = chain[::-1]

    changing = {
        key: tuple(mate for mate in chain if mate in tracked) for key, chain in paths.items()
    }
    for name, joint in joints.items():
        if joint["check_only"] and changing[joint["parent"]] != changing[joint["child"]]:
            raise ValueError(f"Fixed witness {name} crosses independently moving chains")

    def pair_record(first, second, minimum):
        if first not in paths or second not in paths:
            raise ValueError(f"Unknown pair occurrence: {first}, {second}")
        return {"occurrences": [first, second], "minimum_mm": minimum}

    if request.pairs:
        pairs = [pair_record(pair.first, pair.second, pair.minimum_mm) for pair in request.pairs]
    else:
        pairs = [
            pair_record(first, second, request.clearance_mm)
            for first, second in combinations(paths, 2)
            if changing[first] != changing[second]
        ]
        if len(pairs) > 256:
            raise ValueError("More than 256 changing pairs. Choose named pairs for this case.")
    if not pairs:
        raise ValueError("No changing occurrence pairs. Specify the pairs to check.")
    return {
        "revision": request.revision,
        "times_s": request.times_s,
        "tracks": tracks,
        "pairs": pairs,
        "pair_scope": "named" if request.pairs else "changing_relative_poses",
        "paths": paths,
        "query_budget": request.query_budget,
    }


def plan_case(request: MotionCase):
    record = verified_record(request)
    return resolve(request, record["plan"])


def run(request: MotionCase):
    record = verified_record(request)
    case = resolve(request, record["plan"])
    with TemporaryDirectory(dir=outputs() / "v2") as stage:
        root = Path(stage)
        built = build_record(root, record, request.verify_spice)
        case["source"] = {
            "kind": "native",
            "project": request.project,
            "branch": request.branch,
            "revision": request.revision,
            "model_sha256": record["model_sha256"],
        }
        save(root, "motion-case.json", case)
        worker("native_motion_worker", root)
        report = json.loads((root / "motion.json").read_text())
        if request.branch != "main":
            built["branch"] = request.branch
        if report["status"] != "clear":
            built["warnings"].append("MOTION_" + report["status"].upper())
        summary = {
            key: report[key]
            for key in (
                "status",
                "query_count",
                "pair_count",
                "witness",
                "tightest_sample",
                "certified_lower_gap_mm",
            )
        }
        return publish(root, record, built | {"native_motion": summary})

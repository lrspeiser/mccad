"""Inspect, solve and check exact clearance for native assembly revisions."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field, model_validator

from .api import outputs, worker
from .packages import build_record, publish, save, verified_record
from .revisions import Conflict, FeatureID, Materialize, Read, Write, load, trial_record
from .study import digest
from .validation import Strict


class Tree(Read):
    cursor: int = Field(default=0, ge=0, le=288)
    limit: int = Field(default=24, ge=1, le=64)


class Pair(Strict):
    first: FeatureID
    second: FeatureID
    minimum_mm: float = Field(default=0, ge=0, le=5000)

    @model_validator(mode="after")
    def distinct(self):
        if self.first == self.second:
            raise ValueError("Use two distinct occurrences")
        return self


class Fit(Materialize):
    pairs: list[Pair] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def unique(self):
        pairs = {tuple(sorted((pair.first, pair.second))) for pair in self.pairs}
        if len(pairs) != len(self.pairs):
            raise ValueError("Repeat each occurrence pair only once")
        return self


def tree(request: Tree):
    record = load(request)
    plan = record["plan"]
    graph = plan["model"]
    kinematics = plan.get("kinematics", {})
    definitions = graph["parts"]
    local = kinematics.get("local_poses", {})
    nodes = []
    for name, frame in graph.get("frames", {}).items():
        nodes.append(
            {
                "name": name,
                "kind": "frame",
                "parent": frame.get("parent"),
                "world_pose": plan["frame_poses"][name],
            }
        )
    for name, occ in graph["occurrences"].items():
        nodes.append(
            {
                "name": name,
                "kind": "occurrence",
                "parent": occ.get("frame"),
                "part": occ["part"],
                "connectors": definitions[occ["part"]].get("connectors", {}),
                "local_pose": local.get(
                    name, {key: occ[key] for key in ("origin", "rotation") if key in occ}
                ),
                "world_pose": plan["placements"][name],
            }
        )
    end = request.cursor + request.limit
    return {
        "project": record["project"],
        "revision": record["revision"],
        "nodes": nodes[request.cursor : end],
        "next_cursor": end if end < len(nodes) else None,
        "mates": graph.get("mates", {}),
        "degrees_of_freedom": kinematics.get("degrees_of_freedom", 0),
    }


def solve(request: Write):
    try:
        record = trial_record(request)
    except Conflict:
        raise
    except ValueError as exc:
        diagnostic = str(exc)
        code = re.match(r"^(?:MATE [a-z0-9_]+: )?([A-Z_]+):", diagnostic)
        return {
            "status": "invalid",
            "code": code[1] if code else "ASSEMBLY_INVALID",
            "diagnostic": diagnostic,
        }
    plan = record["plan"]
    return {
        "status": "solved",
        "project": request.project,
        "base": request.base,
        "proposed_revision": digest(record),
        "world_poses": plan["placements"],
        "kinematics": plan.get("kinematics", {}),
    }


def check_fit(request: Fit):
    record = verified_record(request)
    names = record["plan"]["model"]["occurrences"].keys()
    for pair in request.pairs:
        if pair.first not in names or pair.second not in names:
            raise ValueError(f"Unknown pair occurrence: {pair.first}, {pair.second}")
    with TemporaryDirectory(dir=outputs() / "v2") as stage:
        root = Path(stage)
        built = build_record(root, record, request.verify_spice)
        save(root, "fit-request.json", request.model_dump())
        worker("native_fit", root)
        measures = json.loads((root / "fit.json").read_text())
        if request.branch != "main":
            built["branch"] = request.branch
        if not all(row["passed"] for row in measures["pairs"]):
            built["warnings"].append("ASSEMBLY_CLEARANCE")
        return publish(root, record, built | {"fit": measures})

"""Audit engineering experiments and publish a reproducible release decision."""

import math
import os
import statistics
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .api import outputs
from .assembly_edit import Digest
from .packages import index_large_files, save, sha
from .revisions import sign
from .validation import Strict

TERMINALS = {"delivered", "lost", "jammed", "retained"}
REQUIRED = {
    "geometry": "verified",
    "display_fidelity": "verified",
    "joint_travel": "measured",
    "load_paths": "verified",
    "tolerance_stack": "verified",
    "piece_characterization": "measured",
    "pinch_fixture": "measured",
    "tray_calibration": "measured",
    "baseline": "measured",
    "heldout_comparison": "measured",
    "structural": "verified",
    "manufacturing": "verified",
    "prototype": "measured",
}


class Event(Strict):
    ball: str = Field(min_length=1, max_length=60)
    time_s: float = Field(ge=0)
    kind: Literal["accepted", "reseated", "contact", "delivered", "lost", "jammed", "retained"]
    outlet: Literal["left", "right"] | None = None
    geometry_id: str | None = None

    @model_validator(mode="after")
    def outlet_check(self):
        if (self.outlet is not None) != (self.kind == "delivered"):
            raise ValueError("identify the outlet on every delivered event")
        return self


class Run(Strict):
    design: Literal["stock", "passive", "active"]
    seed: int = Field(ge=0)
    load: Literal["low", "partial", "full"]
    source: Digest
    protocol_sha256: Digest
    horizon_s: float = Field(gt=0)
    provenance: Literal["simulated", "measured"]
    events: list[Event]


def evaluate(run):
    accepted = {}
    stable = set()
    terminal = {}
    exits = Counter()
    latencies = []
    last = -1.0
    for row in run.events:
        if row.time_s < last or row.time_s > run.horizon_s:
            raise ValueError("event times must be ordered within the run")
        last = row.time_s
        key = row.ball
        if row.kind == "accepted":
            if key in accepted:
                raise ValueError(f"duplicate ball {key}")
            accepted[key] = row.time_s
            continue
        if key not in accepted or key in terminal:
            raise ValueError(f"event on unknown or terminal ball {key}")
        if row.kind == "reseated":
            stable.add(key)
        if row.kind in TERMINALS:
            terminal[key] = row.kind
        if row.kind == "delivered":
            exits[row.outlet] += 1
            latencies.append(row.time_s - accepted[key])
    if terminal.keys() != accepted.keys():
        raise ValueError("run does not account for every accepted ball")

    def percentile(fraction):
        if not latencies:
            return None
        data = sorted(latencies)
        index = (len(data) - 1) * fraction
        a, b = math.floor(index), math.ceil(index)
        return data[a] + (data[b] - data[a]) * (index - a)

    count = Counter(terminal.values())
    return {
        "accepted": len(accepted),
        "usable_capacity": sum(
            key in stable and result == "delivered" for key, result in terminal.items()
        ),
        "delivered": count["delivered"],
        "outlets": {key: exits[key] for key in ("left", "right")},
        "delivered_per_s": count["delivered"] / run.horizon_s,
        "latency_p50_s": percentile(0.50),
        "latency_p95_s": percentile(0.95),
        "jams": count["jammed"],
        "jams_per_100": 100 * count["jammed"] / len(accepted) if accepted else None,
        "lost": count["lost"],
        "retained": count["retained"],
    }


def compare_runs(baseline, candidate, heldout_seeds):
    from random import Random

    def indexed(runs):
        by_key = {}
        for run in runs:
            key = (run.seed, run.load)
            if key in by_key:
                raise ValueError("duplicate seed and load")
            by_key[key] = run
        return by_key

    left, right = indexed(baseline), indexed(candidate)
    if left.keys() != right.keys() or not left:
        raise ValueError("runs must have the same nonempty paired seeds and loads")
    if {k[0] for k in left} != set(heldout_seeds):
        raise ValueError("run set does not match the frozen holdout")

    deltas = []
    rows = []
    for key in sorted(left):
        a0, b0 = left[key], right[key]
        if (a0.protocol_sha256, a0.horizon_s, a0.provenance) != (
            b0.protocol_sha256,
            b0.horizon_s,
            b0.provenance,
        ):
            raise ValueError("paired runs used different protocols, timing or provenance")
        if a0.design != "stock" or b0.design == "stock":
            raise ValueError("compare an alternative with the stock robot")
        a, b = evaluate(a0), evaluate(b0)
        if a["accepted"] != b["accepted"]:
            raise ValueError("paired runs have different accepted workloads")
        change = b["delivered_per_s"] - a["delivered_per_s"]
        deltas.append(change)
        rows.append(
            {
                "seed": key[0],
                "load": key[1],
                "stock": a,
                "alternative": b,
                "delta_balls_per_s": change,
            }
        )
    rng = Random(1440)
    by_seed = {
        seed: [row["delta_balls_per_s"] for row in rows if row["seed"] == seed]
        for seed in heldout_seeds
    }
    samples = sorted(
        statistics.mean(
            value
            for seed in rng.choices(heldout_seeds, k=len(heldout_seeds))
            for value in by_seed[seed]
        )
        for _ in range(3000)
    )
    old = statistics.mean(row["stock"]["delivered_per_s"] for row in rows)
    new = statistics.mean(deltas)
    return {
        "pairs": rows,
        "delta_balls_per_s": new,
        "relative_change": new / old if old else None,
        "paired_seed_bootstrap_95": [samples[75], samples[2924]],
        "stock_total_by_outlet": {
            key: sum(r["stock"]["outlets"][key] for r in rows) for key in ("left", "right")
        },
        "alternative_total_by_outlet": {
            key: sum(r["alternative"]["outlets"][key] for r in rows) for key in ("left", "right")
        },
    }


class Evidence(Strict):
    subject: str = Field(pattern=r"^[a-z_]{1,50}$")
    source: Digest
    design: Digest
    protocol: Digest
    method: Literal["verified", "measured", "simulated"]
    verdict: Literal["passed", "failed", "inconclusive"]
    detail: str = Field(min_length=8, max_length=1500)
    files: dict[str, Digest] = Field(min_length=1, max_length=100)


class GateRequest(Strict):
    source: Digest
    design: Digest
    protocol: Digest
    rollback: Digest


def decision(request, evidence):
    records = {}
    for record in evidence:
        if (record.source, record.design, record.protocol) != (
            request.source,
            request.design,
            request.protocol,
        ):
            raise ValueError("evidence belongs to a different source, design or protocol")
        if record.subject not in REQUIRED or record.subject in records:
            raise ValueError(f"unknown or duplicate evidence subject {record.subject}")
        records[record.subject] = record
    blockers = []
    for key, method in REQUIRED.items():
        record = records.get(key)
        if record is None:
            blockers.append({"subject": key, "reason": "missing", "required_method": method})
        elif record.method != method:
            blockers.append(
                {"subject": key, "reason": "method_mismatch", "required_method": method}
            )
        elif record.verdict != "passed":
            blockers.append({"subject": key, "reason": record.verdict})
    return {
        "decision": "hold" if blockers else "eligible_for_review",
        "blockers": blockers,
        "rollback": request.rollback,
        "source": request.source,
        "design": request.design,
        "protocol": request.protocol,
        "evidence_count": len(records),
    }


def gate(request):
    """Read trusted operator-installed evidence from a content-scoped directory."""
    base = outputs() / "qualifications" / request.design
    records = []
    for key in REQUIRED:
        record = base / (key + ".json")
        if not record.is_file():
            continue
        item = Evidence.model_validate_json(record.read_text())
        if item.subject != key:
            raise ValueError("qualification evidence is filed under the wrong subject")
        for name, expected in item.files.items():
            if not name or "/" in name or "\\" in name or name.startswith("."):
                raise ValueError("qualification evidence must reference a flat file name")
            path = base / name
            if path.is_symlink() or not path.is_file() or sha(path) != expected:
                raise ValueError(f"qualification evidence digest mismatch for {key}")
        records.append(item)
    return decision(request, records)


def publish(label, build):
    """Publish diagnostics and replay files as one signed immutable artifact bundle."""
    root = outputs() / "v2"
    root.mkdir(exist_ok=True, parents=True)
    run = uuid4().hex
    with TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)
        summary = build(work)
        manifest = {
            "run": run,
            "variant": label,
            "summary": summary,
            "sha256": {file.name: sha(file) for file in sorted(work.iterdir())},
            **index_large_files(work),
        }
        lifetime = os.getenv("MCCAD_QUALIFICATION_TTL_S")
        if lifetime is not None:
            seconds = int(lifetime)
            if seconds <= 0:
                raise ValueError("qualification bundle lifetime must be positive")
            manifest["expires_at_unix"] = int(time.time()) + seconds
        save(work, "manifest.json", manifest)
        handle = run + "." + sign(run + ":" + sha(work / "manifest.json"))
        work.rename(root / run)
    return manifest | {"handle": handle}

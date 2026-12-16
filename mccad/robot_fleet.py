"""Ordered cross-team module swaps on complete STEP assemblies, with signed replay."""

import itertools
import json
import math
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from .api import outputs, worker
from .assembly_edit import Digest, Handle, Instance, installed, selected
from .packages import publish_files, save, sha, verified_manifest
from .robot_compare import DriveSpec, Point3, RobotInputs, RobotMission
from .robot_field import FieldTest, Routine, route, route_environment
from .robot_systems import Beam, beam_check, beam_response, bounds, inventory
from .validation import Strict

Axis = Literal["+x", "-x", "+y", "-y", "+z", "-z"]
Dimension = Annotated[float, Field(ge=1, le=300)]


def rotation(forward, up):
    def axis(key):
        return np.eye(3)["xyz".index(key[-1])] * (1 if key[0] == "+" else -1)

    x, z = axis(forward), axis(up)
    if x @ z:
        raise ValueError("Forward and up must be perpendicular")
    return np.stack((x, np.cross(z, x), z))


class Entrant(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,26}$")
    source: Digest
    forward: Axis = "+x"
    up: Axis = "+z"
    ground_center_mm: Point3
    modules: list[Instance] = Field(
        default_factory=list,
        max_length=32,
        description="Intake groups. Leave empty to use a unique top-level intake.",
    )
    ignore: list[Instance] = Field(
        default_factory=list,
        max_length=40,
        description="Confirmed reference objects only, e.g. camera cones. Exclusions are explicit.",
    )
    pickup: Instance = Field(
        description="Roller occurrence or group inside the intake. Uses the midpoint of its X envelope."
    )
    retained_kg: float = Field(ge=1, le=200)
    module_kg: float = Field(ge=0.1, le=100)
    track_mm: float = Field(gt=0, le=4000)
    wheelbase_mm: float = Field(gt=0, le=4000)
    retained_cg_mm: Point3 = Field(default_factory=lambda: [0.0, 0.0, 350.0])
    module_cg_mm: Point3 | None = None
    release_x_m: float = Field(gt=0, le=4)
    release_z_m: float = Field(gt=0, le=4)
    drive: DriveSpec = Field(default_factory=DriveSpec)

    @model_validator(mode="after")
    def axes(self):
        rotation(self.forward, self.up)
        if self.drive.extra_mass_per_corner_kg:
            raise ValueError("Include all corner weights in retained_kg")
        return self


class FleetStudy(Strict):
    robots: list[Entrant] = Field(min_length=2, max_length=6)
    shift_mm: list[Annotated[float, Field(ge=0, le=1500)]] = Field(
        default_factory=lambda: list(range(0, 321, 20)), min_length=1, max_length=60
    )
    lift_mm: list[Annotated[float, Field(ge=-300, le=600)]] = Field(
        default_factory=lambda: [0, 10, 20, 30, 40], min_length=1, max_length=24
    )
    rail_width_mm: list[Dimension] = Field(
        default_factory=lambda: [12, 20], min_length=1, max_length=10
    )
    rail_height_mm: list[Dimension] = Field(
        default_factory=lambda: [6, 10, 14, 18], min_length=1, max_length=10
    )
    base_span_mm: float = Field(default=80, ge=10, le=1000)
    min_floor_mm: float = Field(default=2, ge=0, le=100)
    max_roller_bottom_mm: float = Field(default=115, ge=0, le=1000)
    max_front_mm: float = Field(default=1100, gt=0, le=4000)
    min_separation_mm: float = Field(default=1, ge=0, le=100)
    material: Beam = Field(default_factory=Beam)
    mission: RobotMission = Field(default_factory=RobotMission)
    routine: Routine = Field(default_factory=Routine)

    @model_validator(mode="after")
    def budget(self):
        n = len(self.robots)
        if len({r.id for r in self.robots}) != n or len({r.source for r in self.robots}) != n:
            raise ValueError("Use distinct labels and distinct installed CAD digests")
        total = n * (n - 1)
        for v in (self.shift_mm, self.lift_mm, self.rail_width_mm, self.rail_height_mm):
            if len(set(v)) != len(v):
                raise ValueError("Duplicate mechanical setting")
            total *= len(v)
        if total > 8192 or n * (n - 1) * len(self.shift_mm) * len(self.lift_mm) > 1800:
            raise ValueError("Limit the search to 8192 designs and 1800 hardware placements")
        if (
            self.mission.min_target_top_mm
            or self.mission.max_sprint_s
            or self.mission.max_turn_s
            or self.mission.max_stop_m
        ):
            raise ValueError(
                "Use the routine for scoring. Sprint, stop, turn and height gates belong to robot_compare."
            )
        if n * (n - 1) * len(self.routine.actions) * len(self.lift_mm) * len(self.shift_mm) > 12000:
            raise ValueError("Reduce routine length or number of poses")
        return self


def align(spec):
    return align_tree(spec, installed(spec.source))


def align_tree(spec, tree):
    report = inventory(tree, depth=2)
    picks = spec.modules or [
        r["group"] for r in report["groups"] if r["role"] == "intake" and r["group"].count(".") == 1
    ]
    if not spec.modules and (
        len(picks) != 1 or any(r["role"] == "roller assembly" for r in report["groups"])
    ):
        raise ValueError(f"{spec.id}: choose complete module groups using robot_subsystems")

    def ids(keys):
        rows = [p["id"] for g in keys for p in selected(tree, g)]
        if len(rows) != len(set(rows)):
            raise ValueError("Repeated or overlapping group selections")
        return set(rows)

    omitted = ids(spec.ignore)
    if not omitted <= set(report["reference_ids"]):
        raise ValueError("Only recognized construction references may be excluded")
    module = ids(picks)
    pickup = ids([spec.pickup])
    if not pickup <= module or omitted & module:
        raise ValueError("Keep the pickup inside the transferred group and away from exclusions")
    mat = np.eye(4)
    mat[:3, :3] = rotation(spec.forward, spec.up)
    mat[:3, 3] = -mat[:3, :3] @ np.asarray(spec.ground_center_mm)
    host, donor = [], []
    for p in tree["instances"]:
        if p["id"] in omitted:
            continue
        corners = np.array(p["bounds"]).reshape(2, 3) @ mat[:3, :3].T + mat[:3, 3]
        item = p | {
            "matrix": (mat @ p["matrix"]).tolist(),
            "bounds": np.r_[corners.min(0), corners.max(0)].tolist(),
        }
        (donor if p["id"] in module else host).append(item)
    if not host or not donor:
        raise ValueError("Need retained host geometry and transferable hardware")
    contact = bounds([p for p in donor if p["id"] in pickup])
    return {
        "spec": spec,
        "tree": tree,
        "host": host,
        "donor": donor,
        "groups": picks,
        "host_box": bounds(host),
        "module_box": bounds(donor),
        "pickup": contact,
        "normalization": mat.tolist(),
    }


def conflict_intervals(host, donor, z, gap):
    """Return X translations where installed part boxes overlap after Z shift."""
    a, b = host, donor
    # Eliminate parts far from the swept volume before enumerating pairs.
    c = b[:, [1, 2, 4, 5]] + np.array([0, z, 0, z])
    keep = np.all(
        (a[:, [1, 2]] <= c[:, 2:].max(0) + gap) & (a[:, [4, 5]] >= c[:, :2].min(0) - gap), axis=1
    )
    a = a[keep]
    if len(a) * len(b) > 10_000_000:
        raise ValueError("Split the selected hardware into smaller modules")
    i, j = np.where(
        (a[:, 1, None] <= c[None, :, 2] + gap)
        & (a[:, 4, None] >= c[None, :, 0] - gap)
        & (a[:, 2, None] <= c[None, :, 3] + gap)
        & (a[:, 5, None] >= c[None, :, 1] - gap)
    )
    return a[i, 0] - b[j, 3] - gap, a[i, 3] - b[j, 0] + gap, np.flatnonzero(keep)[i], j


def field_input(study, h, d, row):
    x, z = row["shift_mm"], row["lift_mm"]
    box = h["host_box"]
    moved = d["module_box"] + [x, 0, z, x, 0, z]
    host, donor = h["spec"], d["spec"]
    payload = donor.module_kg
    rail = row.get("beam", {}).get("rail_mass_kg", 0.0)
    kg = host.retained_kg + payload + rail
    module = (
        np.array(donor.module_cg_mm)
        if donor.module_cg_mm is not None
        else (d["module_box"][:3] + d["module_box"][3:]) / 2
    ) + [x, 0, z]
    cg = (
        np.asarray(host.retained_cg_mm) * host.retained_kg
        + module * payload
        + rail * np.array([box[3] + x / 2, 0, module[2]])
    ) / kg
    margin = min(host.wheelbase_mm / 2 - abs(cg[0]), host.track_mm / 2 - abs(cg[1]))
    limit = float(9.80665 * margin / cg[2]) if cg[2] > 0 else -1
    pickup = d["pickup"]
    row.update(
        mass_kg=kg,
        cg_mm=cg.tolist(),
        tip_limit_mps2=limit,
        roller_bottom_mm=float(pickup[2] + z),
        floor_mm=float(moved[2]),
    )
    if limit <= 0 or min(box[0], moved[0]) >= 0 or max(box[3], moved[3]) <= 0:
        row["failures"].append("invalid footprint or unstable")
        return None
    return FieldTest(
        routine=study.routine,
        drive=host.drive,
        mission=study.mission,
        mass_kg=kg,
        rear_m=float(-min(box[0], moved[0]) / 1000),
        front_m=float(max(box[3], moved[3]) / 1000),
        half_width_m=float(max(abs(box[1]), abs(box[4]), abs(moved[1]), abs(moved[4])) / 1000),
        pickup_enabled=row["roller_bottom_mm"] <= study.max_roller_bottom_mm,
        pickup_x_m=float(((pickup[0] + pickup[3]) / 2 + x) / 1000),
        release_x_m=host.release_x_m,
        release_z_m=host.release_z_m,
        accel_limit_mps2=min(20.0, limit),
    )


def assess(study, h, d, row, environment):
    test = field_input(study, h, d, row)
    if test is None:
        return
    fail = row["failures"]
    if row["floor_mm"] < study.min_floor_mm:
        fail.append("floor")
    if row["roller_bottom_mm"] > study.max_roller_bottom_mm:
        fail.append("pickup height")
    if test.front_m * 1000 > study.max_front_mm:
        fail.append("extension")
    if study.mission.max_mass_kg and test.mass_kg > study.mission.max_mass_kg:
        fail.append("mass")
    if study.mission.max_width_mm and 2000 * test.half_width_m > study.mission.max_width_mm:
        fail.append("width")
    row.update(front_mm=test.front_m * 1000, pickup_x_mm=test.pickup_x_m * 1000)
    if "separation" in fail or "floor" in fail or row.get("beam", {}).get("failures"):
        return
    row["field"] = route(test, trace=False, environment=environment)
    if row["field"]["state"] != "complete":
        fail.append(row["field"]["state"])
    if row["field"]["collected"] == 0 and any(a.action == "collect" for a in study.routine.actions):
        fail.append("no pickup")
    if row["field"]["scored"] == 0 and any(a.action == "drop" for a in study.routine.actions):
        fail.append("no score")


def grade(row):
    field = row.get("field", {})
    return (
        len(row["failures"]),
        -field.get("coral_points", -1),
        -field.get("collected", -1),
        field.get("time_s", math.inf),
        row["mass_kg"],
        row["shift_mm"],
        row["lift_mm"],
        row["id"],
    )


def finalists(study, h, d, pair, environment):
    a = np.asarray([r["bounds"] for r in h["host"]])
    b = np.asarray([r["bounds"] for r in d["donor"]])
    designs = []
    for z in study.lift_mm:
        left, right, hi, di = conflict_intervals(a, b, z, study.min_separation_mm)
        for x in study.shift_mm:
            overlap = np.flatnonzero((left <= x) & (right >= x))
            hits = [[h["host"][hi[i]]["id"], d["donor"][di[i]]["id"]] for i in overlap[:5]]
            for w, t in itertools.product(study.rail_width_mm, study.rail_height_mm):
                span = x + study.base_span_mm
                beam = beam_response(span, w, t, d["spec"].module_kg, study.material)
                row = {
                    "id": f"swap-{pair}-{len(designs) + 1}",
                    "host": h["spec"].id,
                    "donor": d["spec"].id,
                    "shift_mm": x,
                    "lift_mm": z,
                    "width_mm": w,
                    "height_mm": t,
                    "span_mm": span,
                    "beam": beam,
                    "failures": (["separation"] if hits else []) + beam["failures"],
                    "box_pairs": len(overlap),
                    "examples": hits,
                }
                assess(study, h, d, row, environment)
                designs.append(row)
    return sorted(designs, key=grade)


def simulate_final(root, study, h, d, row):
    from .robot_sim import simulate

    test = field_input(study, h, d, row)
    if not test:
        return
    name = row["id"]
    spec = h["spec"]
    trial = route(test)
    save(root, name + "-field.json", trial)
    alt = test.model_copy(
        update={
            "routine": test.routine.model_copy(
                update={"retarget_pickups": not test.routine.retarget_pickups}
            )
        }
    )
    row["alternate_pickup_route"] = route(alt, trace=False)
    save(root, name + "-alternate.json", route(alt))
    kg = test.mass_kg
    # Model retained mass as a uniform wheelbase rectangle. Include the module's offset.
    yaw = spec.retained_kg * (spec.track_mm**2 + spec.wheelbase_mm**2) / 12e6
    mid = (d["module_box"][:2] + d["module_box"][3:5]) / 2 + [row["shift_mm"], 0]
    yaw += d["spec"].module_kg * float(mid @ mid) * 1e-6
    case = {
        "mass_kg": kg,
        "yaw_inertia_kg_m2": yaw,
        "acceleration_limit_mps2": row["tip_limit_mps2"],
        "brake_limit_mps2": row["tip_limit_mps2"],
        "failures": [],
    }
    simulate(
        root,
        name,
        case,
        RobotInputs(
            id=spec.id,
            center_mm=[0.0, 0.0, 0.0],
            track_mm=spec.track_mm,
            wheelbase_mm=spec.wheelbase_mm,
            drive=spec.drive,
        ),
        study.mission,
    )
    row["drive_check"] = case
    row["failures"].extend(case["failures"])
    if "beam" in row:
        row["beam"] = beam_check(
            row["span_mm"], row["width_mm"], row["height_mm"], d["spec"].module_kg, study.material
        )
        if not row["beam"]["consistent"]:
            row["failures"].append("beam disagreement")


LIMITS = [
    "Review concepts only. Separation uses placed occurrence boxes. A box conflict can be a false positive. Parent internal interference and moving poses are not tested.",
    "Each swap still needs a mechanical interface, fasteners, handoff path and actuation checks. Rail sections are load models, not installed CAD. No fabrication approval.",
    "Assumed mass, CG, inertia, material and motor data. Fixed-heading rectangular field sweep with ideal indexing, release and L1 capture. Not measured rankings.",
]


def robot_hybrid_study(request: FleetStudy) -> dict[str, object]:
    """Generate up to 8192 cross-STEP intake layouts. Screen fit, stress, fatigue, pickup and a shared field routine. Independently simulate parents and finalists. Export a concept via robot_hybrid_export."""
    parent = outputs() / "v2"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as work:
        root = Path(work)
        save(root, "inputs.json", request.model_dump())
        worker("fleet_worker", root, timeout_s=1200)
        summary = json.loads((root / "study.json").read_text())
        return publish_files(
            root, {"status": "review_only", "variant": "fleet-study", "summary": summary}
        )


def run(study, root):
    entries = [align(r) for r in study.robots]
    environment = route_environment(study.routine)
    parents = []
    best = []
    all_rows = []
    reports = []
    for e in entries:
        spec = e["spec"]
        row = {
            "id": "parent-" + spec.id,
            "host": spec.id,
            "donor": spec.id,
            "shift_mm": 0,
            "lift_mm": 0,
            "failures": [],
        }
        assess(study, e, e, row, environment)
        simulate_final(root, study, e, e, row)
        parents.append(
            row
            | {
                "groups": e["groups"],
                "retained": len(e["host"]),
                "transferred": len(e["donor"]),
                "normalization": e["normalization"],
            }
        )
    for pair, (h, d) in enumerate(itertools.permutations(entries, 2), 1):
        designs = finalists(study, h, d, pair, environment)
        shortlist = [r for r in designs if not r["failures"]]
        # Keep a rejected concept when none pass. Never promote a failed study.
        finalist = (shortlist or [r for r in designs if r.get("field")] or designs)[0]
        simulate_final(root, study, h, d, finalist)
        best.append(finalist)
        from .fleet_worker import witness

        reports.append(
            {
                "direct_evidence": witness(h, d, 0, 0),
                "host": h["spec"].id,
                "donor": d["spec"].id,
                "transferred": len(d["donor"]),
                "retained": len(h["host"]),
                "count": len(designs),
                "placements": len(study.shift_mm) * len(study.lift_mm),
                "screened": len(shortlist),
                "failure_counts": dict(Counter(f for r in designs for f in r["failures"])),
                "direct_pairs": next(
                    (r["box_pairs"] for r in designs if r["lift_mm"] == r["shift_mm"] == 0), None
                ),
            }
        )
        all_rows.extend(designs)
    passed = sorted((r for r in best if not r["failures"]), key=grade)
    save(root, "candidates.json", all_rows)
    save(
        root,
        "study.json",
        {
            "parents": parents,
            "directions": reports,
            "finalists": best,
            "count": len(all_rows),
            "recommended_for_review": passed[0]["id"] if passed else None,
            "limits": LIMITS,
        },
    )


class ExportHybrid(Strict):
    handle: Handle
    candidate: str = Field(pattern=r"^swap-[0-9]+-[0-9]+$")
    format: Literal["glb", "step", "both"] = "glb"


def robot_hybrid_export(request: ExportHybrid) -> dict[str, object]:
    """Rebuild a screened or rejected hybrid by ID. Return actual aligned components and a placement manifest. Rejected concepts are explicitly flagged. No implied mounting or fabrication approval."""
    root, meta, _, _ = verified_manifest(request.handle)
    if meta.get("variant") != "fleet-study":
        raise ValueError("Expected a fleet study receipt")
    for f in ("inputs.json", "candidates.json"):
        if sha(root / f) != meta["sha256"][f]:
            raise ValueError("Study was modified")
    row = next(
        (
            r
            for r in json.loads((root / "candidates.json").read_text())
            if r["id"] == request.candidate
        ),
        None,
    )
    if row is None:
        raise ValueError("Unknown hybrid ID")
    parent = outputs() / "v2"
    with TemporaryDirectory(dir=parent) as work:
        folder = Path(work)
        save(folder, "inputs.json", json.loads((root / "inputs.json").read_text()))
        save(folder, "candidate.json", row)
        worker("fleet_worker", folder, request.format, timeout_s=2400)
        return publish_files(
            folder,
            {
                "status": "review_only",
                "variant": "fleet-export",
                "summary": json.loads((folder / "export.json").read_text()),
                "limits": LIMITS,
            },
        )

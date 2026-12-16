"""Hierarchy-aware recognition on imported CAD. Every guess retains its STEP evidence."""

import re
from collections import Counter

import numpy as np
from pydantic import Field

from .assembly_edit import AssemblyBase, installed, revision
from .validation import Strict

# Match product tokens, not substrings such as 'arm' in 'harness armature'.
ROLES = {
    "reference": r"fov|field of view|view cone|keep ?out|swept volume|clearance volume",
    "bumper": r"bumpers?|bumperv\d+",
    "climb": r"climber\w*|climb|latcher|winch",
    "intake": r"intake|collector\w*|pickup|pick up",
    "transfer": r"indexer\d*|conveyor|hopper|feeder|serializer|funnel",
    "manipulator": r"end effector|wrist|gripper|claw|grabber|(?:bb|cb)?arm\d*|pivot arm",
    "lift": r"elevator|lift|carriage|mast",
    "drive": r"swerve\w*|drive ?train|drive ?base|chassis|drive wheel|mk[45]\w*|wheel module",
    "vision": r"cameras?|cams|limelight\w*|photonvision|vision|lens",
    "electrical": r"battery|power distribution|pdh|pdp|imu|orin|roborio|canivore|breaker|electronics",
}
PATTERNS = {k: re.compile(r"\b(?:" + v + r")\b") for k, v in ROLES.items()}


def role(name):
    words = re.sub("[^a-z0-9]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower())
    return next(((k, m[0]) for k, p in PATTERNS.items() if (m := p.search(words))), ("unknown", ""))


class Inventory(AssemblyBase):
    limit: int = Field(default=40, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    depth: int = Field(default=4, ge=1, le=64)


def bounds(rows):
    b = np.asarray([r["bounds"] for r in rows])
    return np.r_[b[:, :3].min(0), b[:, 3:].max(0)]


def inventory(tree, depth=4):
    from .assembly_edit import under

    defs = tree["definitions"]
    groups = {}
    counts = Counter()
    references = []
    votes = {}
    for row in tree["instances"]:
        evidence = [role(name) for name in row["names"]]
        if any(k == "reference" for k, _ in evidence):
            references.append(row["id"])
            continue
        k = next((k for k, _ in reversed(evidence) if k != "unknown"), "unknown")
        counts[k] += 1
        parent = row["parent"]
        for d in range(1, min(depth, len(parent.split("."))) + 1):
            g = ".".join(parent.split(".")[:d])
            if g and g in tree["groups"] and under(parent, g):
                groups.setdefault(g, []).append(row)
                if k != "unknown":
                    votes.setdefault(g, Counter())[k] += 1
    results = []
    for g, rows in groups.items():
        name = tree["groups"][g]["name"]
        k, match = role(name)
        tally = votes.get(g, Counter())
        basis = "name" if match else "unclassified"
        if not match and tally:
            candidate, n = tally.most_common(1)[0]
            if n >= max(3, len(rows) * 0.45):
                k, basis = candidate, "member labels"
        if basis == "unclassified":
            # A repeated corner-module layout is stronger evidence than counting
            # parts. Large control boards may have more components than a wheel.
            corner_groups = {
                p["parent"].split(".")[g.count(".") + 1]
                for p in rows
                if p["parent"].count(".") > g.count(".")
                and any(role(n)[0] == "drive" for n in p["names"][g.count(".") + 1 : -1])
            }
            names = " ".join(r["names"][-1].lower() for r in rows)
            if len(corner_groups) == 4 and len(rows) > 40:
                k, basis, match = "drive", "member labels", "four drive groups"
            elif len(re.findall("indexer", names)) >= 2:
                k, basis, match = "transfer", "member labels", "indexer parts"
            elif names.count("starwheel") >= 3 and ("plate" in names or "tube" in names):
                k, basis, match = "roller assembly", "member labels", "star wheel parts"
        if g.count(".") == 0 and len(groups) > 1 and basis != "name":
            k, basis, match = "assembly", "root", ""
        results.append(
            {
                "group": g,
                "name": name,
                "role": k,
                "basis": basis,
                "matched": match,
                "members": len(rows),
                "bounds_mm": bounds(rows).round(4).tolist(),
                "solid_occurrences": sum(defs[p["ref"]]["kind"] == "Solid" for p in rows),
                "member_votes": dict(tally.most_common(4)),
            }
        )
    results.sort(key=lambda x: (x["group"].count("."), -x["members"], x["group"]))
    return {
        "occurrences": len(tree["instances"]),
        "roles": dict(counts),
        "reference_ids": references,
        "group_count": len(results),
        "groups": results,
        "scope": "Label hypotheses only. Groups nest. Review frame, suppression and interfaces before any transfer.",
    }


def robot_subsystems(request: Inventory) -> dict[str, object]:
    """Find candidate subsystems in installed CAD or a signed assembly edit. Page the evidence, counts and physical bounds. No changes."""
    tree = installed(request.source) if request.source else revision(request.base)[1]
    result = inventory(tree, request.depth)
    result["groups"] = result["groups"][request.offset : request.offset + request.limit]
    return dict(source=tree["source"], **result)


class Beam(Strict):
    """Proposed pair of solid rails. N, mm, MPa. Illustrative material inputs only."""

    modulus_mpa: float = Field(default=69000, gt=0, le=1e6)
    yield_mpa: float = Field(default=240, gt=0, le=5000)
    ultimate_mpa: float = Field(default=290, gt=0, le=6000)
    reference_amplitude_mpa: float = Field(default=75, gt=0, le=2000)
    reference_cycles: int = Field(default=1000000, ge=1, le=10**10)
    exponent: float = Field(default=5, ge=1, le=15)
    cycles: int = Field(default=100000, ge=1, le=10**10)
    density_kg_m3: float = Field(default=2700, gt=0, le=30000)
    dynamic_factor: float = Field(default=2.5, gt=1, le=20)
    stress_concentration: float = Field(default=1.6, ge=1, le=20)
    allowable_mm: float = Field(default=2, gt=0, le=100)
    min_factor: float = Field(default=2, ge=1, le=20)


def beam_response(length, width, height, kg, spec):
    """Two cantilevers. Static 1g to peak load. Elastic tip load and distributed rail self-weight."""
    from .robot_sim import G

    mass = 2 * length * width * height * spec.density_kg_m3 * 1e-9
    force = kg * G / 2
    weight = mass * G / 2
    inertia = width * height**3 / 12
    stress = (force + weight / 2) * length * height / 2 / inertia * spec.stress_concentration
    peak = stress * spec.dynamic_factor
    deflection = (
        (force / 3 + weight / 8) * spec.dynamic_factor * length**3 / (spec.modulus_mpa * inertia)
    )
    mean = (stress + peak) / 2
    alternating = (peak - stress) / 2
    corrected = alternating / (1 - mean / spec.ultimate_mpa) if mean < spec.ultimate_mpa else None
    damage = (
        (spec.cycles / spec.reference_cycles)
        * (corrected / spec.reference_amplitude_mpa) ** spec.exponent
        if corrected is not None
        else None
    )
    failures = []
    if peak * spec.min_factor > spec.yield_mpa or peak >= spec.ultimate_mpa:
        failures.append("strength")
    if deflection > spec.allowable_mm:
        failures.append("deflection")
    if damage is None or damage >= 1:
        failures.append("fatigue")
    return {
        "rail_mass_kg": mass,
        "stress_mpa": peak,
        "yield_factor": spec.yield_mpa / peak,
        "tip_mm": deflection,
        "goodman_mpa": corrected,
        "miner_damage": damage,
        "failures": failures,
    }


def beam_check(length, width, height, kg, spec):
    """Independent Euler-Bernoulli FE check with consistent distributed load and fixed root."""
    from .robot_sim import G

    r = beam_response(length, width, height, kg, spec)
    count = 10
    L = length / count
    EI = spec.modulus_mpa * width * height**3 / 12
    k = (
        EI
        / L**3
        * np.array(
            [
                [12, 6 * L, -12, 6 * L],
                [6 * L, 4 * L * L, -6 * L, 2 * L * L],
                [-12, -6 * L, 12, -6 * L],
                [6 * L, 2 * L * L, -6 * L, 4 * L * L],
            ]
        )
    )
    K = np.zeros((2 * count + 2,) * 2)
    f = np.zeros(2 * count + 2)
    for i in range(count):
        sl = slice(2 * i, 2 * i + 4)
        K[sl, sl] += k
        f[sl] += (
            G
            * spec.dynamic_factor
            * r["rail_mass_kg"]
            / (2 * count)
            * np.array([0.5, L / 12, 0.5, -L / 12])
        )
    f[-2] += kg * G * spec.dynamic_factor / 2
    u = np.zeros_like(f)
    u[2:] = np.linalg.solve(K[2:, 2:], f[2:])
    stress = abs((K @ u - f)[1]) * 6 * spec.stress_concentration / (width * height**2)
    match = bool(np.allclose([u[-2], stress], [r["tip_mm"], r["stress_mpa"]], atol=1e-9, rtol=1e-7))
    return dict(
        consistent=match,
        fe_stress_mpa=float(stress),
        fe_tip_mm=float(u[-2]),
        deflection_mm=u[::2].tolist(),
        **r,
    )


class MountCheck(Strict):
    length_mm: float = Field(ge=5, le=3000)
    width_mm: float = Field(ge=1, le=300)
    height_mm: float = Field(ge=1, le=300)
    load_kg: float = Field(ge=0.01, le=200)
    material: Beam = Field(default_factory=Beam)


def robot_mount_check(request: MountCheck) -> dict[str, object]:
    """Evaluate a proposed two-rail support under cyclic vertical load with 10 beam elements per side, static yield, deflection, Goodman correction and Miner damage."""
    return beam_check(
        request.length_mm, request.width_mm, request.height_mm, request.load_kg, request.material
    )

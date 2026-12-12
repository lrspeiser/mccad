"""Finite design space, synthetic catalog, and an auditable beam + DC screen."""

import hashlib
import json
from dataclasses import asdict, dataclass
from itertools import product
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

G = 9.80665
BOARD = {"length_mm": 24, "width_mm": 16, "height_mm": 1.6, "populated_mass_g": 2.0}
# Illustrative stock. Nominal E and assumed lower yield, not design allowables.
STOCK = {
    "demo-light": {"density_kg_m3": 2700, "young_mpa": 69000, "nu": 0.33, "yield_mpa": 220},
    "demo-dense": {"density_kg_m3": 7800, "young_mpa": 200000, "nu": 0.30, "yield_mpa": 300},
}
DIVIDERS = {"pair-1k": 1000, "pair-4k7": 4700, "pair-22k": 22000}
VIN, LOAD_OHM, TOL = 3.3, 100000, 0.01
Backend = Literal["cpu", "metal"]
Family = Literal["plate", "tee", "channel", "box"]
Width = Annotated[float, Field(ge=16, le=60)]
Height = Annotated[float, Field(ge=3, le=20)]
Gauge = Annotated[float, Field(ge=0.5, le=6)]


class Study(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, strict=True, validate_default=True
    )

    schema_version: Literal["carrier.v1"] = "carrier.v1"
    span_mm: float = Field(default=140, ge=60, le=400)
    end_force_n: float = Field(default=10, gt=0, le=100)
    upset_g: float = Field(default=8, ge=1, le=30)
    min_yield_ratio: float = Field(default=2, ge=1, le=20)
    max_tip_mm: float = Field(default=0.5, gt=0, le=10)
    max_mass_g: float = Field(default=100, gt=0, le=5000)
    min_output_v: float = Field(default=1.55, gt=0, lt=VIN)
    max_supply_mw: float = Field(default=6, gt=0, le=100)
    families: list[Family] = Field(
        default=["plate", "tee", "channel", "box"], min_length=1, max_length=4
    )
    widths_mm: list[Width] = Field(default=[18, 22, 26, 30], min_length=1, max_length=12)
    depths_mm: list[Height] = Field(default=[6, 8, 10, 12], min_length=1, max_length=12)
    gauges_mm: list[Gauge] = Field(default=[1, 1.5, 2, 2.5], min_length=1, max_length=12)
    materials: list[Literal["demo-light", "demo-dense"]] = Field(default=list(STOCK), min_length=1)
    dividers: list[Literal["pair-1k", "pair-4k7", "pair-22k"]] = Field(
        default=list(DIVIDERS), min_length=1
    )

    @model_validator(mode="after")
    def check_space(self):
        for name, values in self.model_dump().items():
            if isinstance(values, list) and len(values) != len(set(values)):
                raise ValueError(f"duplicate option in {name}")
        if set(self.families) - {"plate"} and min(self.depths_mm) <= 2 * max(self.gauges_mm):
            raise ValueError("non-plate depth must exceed twice the largest gauge")
        count = sum(1 if f == "plate" else len(self.depths_mm) for f in self.families)
        count *= (
            len(self.widths_mm) * len(self.gauges_mm) * len(self.materials) * len(self.dividers)
        )
        if count > 4096:
            raise ValueError("local limit is 4096 candidates")
        return self


def digest(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Section:
    family: Family
    width_mm: float
    depth_mm: float
    gauge_mm: float
    material: str

    def rectangles(self):
        """Disjoint section rectangles (center y, center z, width, height), top z=0."""
        b, h, t = self.width_mm, self.depth_mm, self.gauge_mm
        yield 0, -t / 2, b, t
        if self.family == "tee":
            yield 0, -(h + t) / 2, t, h - t
        elif self.family in ("channel", "box"):
            leg = h - 2 * t if self.family == "box" else h - t
            for sign in (-1, 1):
                yield sign * (b - t) / 2, -t - leg / 2, t, leg
            if self.family == "box":
                yield 0, -h + t / 2, b, t

    def section(self):
        rects = list(self.rectangles())
        area = sum(b * h for _, _, b, h in rects)
        z0 = sum(b * h * z for _, z, b, h in rects) / area
        inertia = sum(b * h**3 / 12 + b * h * (z - z0) ** 2 for _, z, b, h in rects)
        return area, z0, inertia


@dataclass(frozen=True)
class Part(Section):
    divider: str


def sections(families, widths, depths, gauges, materials):
    for f in families:
        for w, t in product(widths, gauges):
            for h, m in product([t] if f == "plate" else depths, materials):
                yield Section(f, w, h, t, m)


def enumerate_parts(s):
    for shape in sections(s.families, s.widths_mm, s.depths_mm, s.gauges_mm, s.materials):
        for r in s.dividers:
            yield Part(**asdict(shape), divider=r)


def inputs(p):
    a, z, i = p.section()
    m = STOCK[p.material]
    return [
        a,
        max(-z, p.depth_mm + z),
        i,
        m["density_kg_m3"],
        m["young_mpa"],
        m["yield_mpa"],
        DIVIDERS[p.divider],
    ]


def bending(a, c, i, rho, e, length, accel, end_n):
    """Euler-Bernoulli cantilever, dimensions in mm, acceleration in N/g."""
    beam_g = a * length * rho * 1e-6
    body_n = accel * beam_g
    tip = (end_n / 3 + body_n / 8) * length**3 / (e * i)
    stress = (end_n + body_n / 2) * length * c / i
    return beam_g, tip, stress


def evaluate(xp, data, s, *, load_g=None):
    """One array lane per complete design. Units are N, mm, MPa, g, V and mW."""
    a, c, i, rho, e, sy, r = (data[:, j] for j in range(7))
    board_g = BOARD["populated_mass_g"]
    accel = (s.upset_g if load_g is None else load_g) * G / 1000
    end_n = s.end_force_n + accel * board_g
    beam_g, tip, stress = bending(a, c, i, rho, e, s.span_mm, accel, end_n)
    total = beam_g + board_g
    # R1 above R2; 100k receiver in parallel with R2. Worst cases at tolerance corners.
    low, high = r * (1 - TOL), r * (1 + TOL)
    bottom = low * LOAD_OHM / (low + LOAD_OHM)
    v_min = VIN * bottom / (high + bottom)
    mw_max = 1000 * VIN**2 / (low + bottom)
    return xp.stack([total, total * G / 1000, tip, stress, sy / stress, v_min, mw_max], axis=1)


METRICS = (
    "mass_g",
    "weight_n",
    "tip_mm",
    "stress_mpa",
    "yield_ratio",
    "output_min_v",
    "supply_max_mw",
)
OBJECTIVES = ("mass_g", "tip_mm", "supply_max_mw")


def failures(s, m):
    checks = {
        "mass": m["mass_g"] <= s.max_mass_g,
        "tip": m["tip_mm"] <= s.max_tip_mm,
        "yield": m["yield_ratio"] >= s.min_yield_ratio,
        "voltage": m["output_min_v"] >= s.min_output_v,
        "power": m["supply_max_mw"] <= s.max_supply_mw,
    }
    return [k for k, ok in checks.items() if not ok]


def frontier(rows):
    """Ascending lexicographic pass. Retain distinct ties and exclude failed rows."""
    front = []
    best = {}
    for row in sorted(
        (r for r in rows if not r["failed"]),
        key=lambda r: (*(r["metrics"][k] for k in OBJECTIVES), r["id"]),
    ):
        mass, tip, power = (row["metrics"][k] for k in OBJECTIVES)
        # Only three possible power levels. Keep the best tip at each, then lightest tie.
        if any(
            w <= power and d <= tip and (w < power or d < tip or m < mass)
            for w, (d, m) in best.items()
        ):
            continue
        best[power] = (tip, mass)
        front.append(row)
    return front


def screen(s: Study, backend: Backend = "cpu"):
    parts = list(enumerate_parts(s))
    data = np.array([inputs(p) for p in parts], dtype=np.float64)
    values = evaluate(np, data, s)
    parity = None
    if backend == "metal":
        import mlx.core as mx

        if not mx.metal.is_available():
            raise RuntimeError("Metal device unavailable")
        with mx.stream(mx.gpu):
            gpu = np.asarray(evaluate(mx, mx.array(data.astype(np.float32)), s))
        parity = float(np.max(np.abs(gpu / values - 1)))
        if not np.isfinite(gpu).all() or parity > 2e-5:
            raise ArithmeticError("Metal result outside CPU reference tolerance")
    elif backend != "cpu":
        raise ValueError("unknown backend")
    study_hash = digest([s.model_dump(), STOCK, BOARD, DIVIDERS, VIN, LOAD_OHM, TOL, G])
    rows = []
    for p, v in zip(parts, values.tolist(), strict=True):
        metrics = dict(zip(METRICS, v, strict=True))
        part = asdict(p)
        rows.append(
            {
                "id": digest([study_hash, part])[:24],
                "part": part,
                "metrics": metrics,
                "failed": failures(s, metrics),
            }
        )
    front = frontier(rows)
    summary = {
        "study_sha256": study_hash,
        "evaluated": len(rows),
        "feasible": sum(not r["failed"] for r in rows),
        "front_count": len(front),
        "objectives": OBJECTIVES,
        "selected": front[0] if front else None,
        "selection_rule": "lowest mass, then tip deflection, then supply power, then ID",
        "rejected_by": {
            k: sum(k in r["failed"] for r in rows)
            for k in ("mass", "tip", "yield", "voltage", "power")
        },
        "metal_max_relative_error": parity,
        "decision_backend": "cpu-float64",
        "fidelity": "beam + loaded divider bounds only",
    }
    return summary, front, rows

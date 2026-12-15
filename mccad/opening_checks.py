"""Compare top-face circles with independent mating requirements in the part frame."""

import math

from pydantic import Field, model_validator

from .validation import Strict


class OpeningCheck(Strict):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,15}$")
    x_mm: float = Field(ge=-10000, le=10000)
    y_mm: float = Field(ge=-10000, le=10000)
    diameter_mm: float = Field(gt=0, le=20000)
    center_tolerance_mm: float = Field(ge=0, le=100, description="Maximum radial XY error, in mm.")
    diameter_tolerance_mm: float = Field(ge=0, le=100)
    capture_radius_mm: float = Field(
        gt=0,
        le=10000,
        description="Disjoint search radius for associating a measured opening. This never increases the tolerance.",
    )

    @model_validator(mode="after")
    def valid_limits(self):
        if self.capture_radius_mm < self.center_tolerance_mm:
            raise ValueError("Capture radius must include the full center tolerance")
        if self.diameter_tolerance_mm >= self.diameter_mm:
            raise ValueError("The minimum opening diameter must be positive")
        return self


def validate_pattern(checks):
    for i, a in enumerate(checks):
        for b in checks[:i]:
            if a.name.casefold() == b.name.casefold():
                raise ValueError("Name each opening requirement once")
            if (
                math.hypot(a.x_mm - b.x_mm, a.y_mm - b.y_mm)
                <= a.capture_radius_mm + b.capture_radius_mm + 1e-7
            ):
                raise ValueError(
                    "Separate opening capture regions to prevent ambiguous assignments"
                )


def measure_pattern(checks, openings):
    """Every requirement must match exactly one circle and every circle must be accounted for."""
    if not checks:
        return None
    matched = set()
    rows = []
    for check in checks:
        xy = (check["x_mm"], check["y_mm"])
        candidates = [
            o
            for o in openings
            if math.dist(xy, o["center_mm"][:2]) <= check["capture_radius_mm"] + 1e-8
        ]
        row = {
            **check,
            "candidates": [o["id"] for o in candidates],
            "actual": None,
            "passed": False,
        }
        if len(candidates) != 1:
            row["status"] = "ambiguous" if candidates else "missing"
        else:
            actual = candidates[0]
            matched.add(actual["id"])
            error = math.dist(xy, actual["center_mm"][:2])
            diameter_delta = actual["diameter_mm"] - check["diameter_mm"]
            center_ok = error <= check["center_tolerance_mm"] + 1e-8
            size_ok = abs(diameter_delta) <= check["diameter_tolerance_mm"] + 1e-8
            row.update(
                actual=actual,
                center_error_mm=error,
                diameter_delta_mm=diameter_delta,
                center_passed=center_ok,
                diameter_passed=size_ok,
                passed=center_ok and size_ok,
                status="pass" if center_ok and size_ok else "outside_tolerance",
            )
        rows.append(row)
    unmatched = [o["id"] for o in openings if o["id"] not in matched]
    return {
        "checks": rows,
        "unmatched": unmatched,
        "passed": not unmatched and all(r["passed"] for r in rows),
    }

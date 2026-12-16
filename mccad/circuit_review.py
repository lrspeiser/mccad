"""Planning routes and explicit constant-current scenarios. No electrical ratings inferred."""

import csv
import io
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .delivery import signed_bytes
from .validation import Strict

Name = Annotated[str, Field(min_length=1, max_length=90)]
Point = Annotated[
    list[Annotated[float, Field(ge=-100000, le=100000)]], Field(min_length=3, max_length=3)
]


class Cable(Strict):
    """Points run from source to sink in assembly coordinates, in mm."""

    net: Literal["power", "return", "signal", "data", "CAN0"]
    source: Name
    sink: Name
    cable: Name
    points_mm: list[Point] = Field(min_length=2, max_length=64)
    channel: str = Field(default="", max_length=32)
    protection: str = Field(default="", max_length=70)
    slack_mm: float = Field(default=0, ge=0, le=10000)


class Load(Strict):
    device: Name
    current_a: float = Field(ge=0, le=1e5)
    loop_mohm: float = Field(
        ge=0,
        le=1e6,
        description="Total outward and return path resistance including contacts for this branch.",
    )
    min_v: float | None = Field(default=None, gt=0, le=1e4)


class PowerCase(Strict):
    source_v: float = Field(gt=0, le=1e4)
    common_mohm: float = Field(
        ge=0,
        le=1e6,
        description="Shared supply and return, including source resistance if applicable",
    )
    current_limit_a: float | None = Field(default=None, gt=0, le=1e5)
    loads: list[Load] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def unique(self):
        if len({x.device for x in self.loads}) != len(self.loads):
            raise ValueError("Specify each load once")
        return self


def power_budget(case: PowerCase):
    current = sum(x.current_a for x in case.loads)
    bus = case.source_v - current * case.common_mohm / 1000
    rows = []
    loss = (case.source_v - bus) * current
    checks = []

    def check(label, ok, detail):
        checks.append({"label": label, "status": "passed" if ok else "failed", "detail": detail})

    if case.current_limit_a is not None:
        check(
            "Supply current",
            current <= case.current_limit_a,
            f"{current:g} A vs {case.current_limit_a:g} A input limit",
        )
    for x in case.loads:
        drop = x.current_a * x.loop_mohm / 1000
        voltage = bus - drop
        loss += x.current_a * drop
        if voltage <= 0 or x.min_v is not None:
            check(
                x.device + " voltage",
                voltage > 0 and voltage >= (x.min_v or 0),
                f"{voltage:.3f} V at load · minimum {x.min_v or 0:g} V",
            )
        rows.append(
            {
                "device": x.device,
                "current_a": x.current_a,
                "voltage_v": voltage,
                "branch_drop_v": drop,
                "loss_w": drop * x.current_a,
            }
        )
    return {
        "source_v": case.source_v,
        "bus_v": bus,
        "total_a": current,
        "input_w": case.source_v * current,
        "loss_w": loss,
        "branches": rows,
        "checks": checks,
        "scope": "Constant-current DC estimate for listed loads only. A nonpositive result means the assumed load cannot be sustained. Inrush, transients, protection, temperature and real connector ratings remain open.",
    }


def electrical(root, manifest, read, cables, power):
    data = read("electrical.json")
    links = []
    ids = []
    warnings = []
    if data and "wiring.csv" in manifest["sha256"]:
        loc = data["anchors_mm_relative_to_frame_center_xy"]
        axes = read("drive.json")["axes"]
        offset = [sum(row["origin"][i] for row in axes.values()) / len(axes) for i in (0, 1)] + [0]

        def absolute(label):
            return [round(x + y, 4) for x, y in zip(loc[label], offset, strict=True)]

        for row in csv.DictReader(io.StringIO(signed_bytes(root, manifest, "wiring.csv").decode())):
            a, b = absolute(row["from"]), absolute(row["to"])
            points = [a, [b[0], a[1], a[2]], [b[0], b[1], a[2]], b]
            links.append(
                {
                    "source": row["from"],
                    "sink": row["to"],
                    "net": row["net"],
                    "cable": row["cable"],
                    "channel": row["channel"],
                    "protection": row["protection"],
                    "allowance_mm": float(row["allowance_mm"]),
                    "points_mm": points,
                }
            )
        ids = list(csv.DictReader(io.StringIO(signed_bytes(root, manifest, "can.csv").decode())))
        if len({row["suggested_id"] for row in ids}) != len(ids):
            warnings.append("Duplicate suggested CAN address")
        if [(r["source"], r["sink"]) for r in links if r["net"] == "CAN0"] != list(
            zip(data["can_order"], data["can_order"][1:], strict=False)
        ):
            warnings.append("CAN links differ from the planned bus order")
    for cable in cables:
        length = sum(
            math.dist(a, b) for a, b in zip(cable.points_mm, cable.points_mm[1:], strict=False)
        )
        if length == 0 or cable.source == cable.sink:
            raise ValueError("A cable needs distinct endpoints and positive route length")
        links.append(cable.model_dump() | {"allowance_mm": round(length + cable.slack_mm, 3)})
    if not links and not power:
        return None
    channels = [(r["source"], r["channel"]) for r in links if r["channel"]]
    if len(set(channels)) != len(channels):
        warnings.append("Duplicate source channel assignment")
    budget = power_budget(power) if power else None
    if budget and links:
        unknown = {x.device for x in power.loads} - {row["sink"] for row in links}
        if unknown:
            warnings.append("Unmatched load devices: " + ", ".join(sorted(unknown)))
    groups = {}
    for link in links:
        groups[link["cable"]] = groups.get(link["cable"], 0) + link["allowance_mm"]
    return {
        "links": links,
        "addresses": ids,
        "lengths_mm": groups,
        "warnings": warnings,
        "power": budget,
        "scope": "Planned paths in assembly mm. Generated endpoints may share grouped anchors. Lengths include allowances. Verify real ports, clearance, bend radii, protection and terminations separately.",
    }

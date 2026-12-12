"""Parametric instrument enclosure that compiles to the public model.v1 graph."""

from itertools import product
from math import pi
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .study import DIVIDERS, LOAD_OHM, VIN

DENSITY = {"polymer": 1150, "aluminum": 2700}
PCB_DENSITY, CONNECTOR_DENSITY, CHIP_DENSITY, SCREW_DENSITY = 1850, 1650, 3000, 7800
PITCH = 4.0
PCB_HOLES = list(product((4, 56), (4, 36)))
# Locations are measured from the board's left edge and front edge. +Y points inward.
RESISTORS = (("r1", -2, "vin", "sense"), ("r2", 2, "sense", "0"))
NETS = ("vin", "sense", "0")


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, validate_default=True
    )


class Enclosure(Strict):
    kind: Literal["enclosure.v1"] = "enclosure.v1"
    width_mm: float = Field(default=88, ge=84, le=120)
    depth_mm: float = Field(default=54, ge=52, le=80)
    height_mm: float = Field(
        default=20, ge=18, le=36, description="Floor to rim, excluding 2 mm lid"
    )
    wall_mm: float = Field(default=2, ge=1.5, le=3)
    port_x_mm: float = Field(default=30, ge=10, le=50, description="J1 center from PCB left")
    clearance_mm: float = Field(default=0.5, ge=0.1, le=1.0)
    material: Literal["polymer", "aluminum"] = "polymer"
    divider: Literal["pair-1k", "pair-4k7", "pair-22k"] = "pair-4k7"
    ambient_c: float = Field(default=35, ge=-20, le=60)
    auxiliary_heat_w: float = Field(default=2, ge=0, le=20)
    film_w_m2k: float = Field(default=7.5, ge=1, le=100)
    max_surface_c: float = Field(default=50, ge=0, le=120)

    @model_validator(mode="after")
    def fits(self):
        for key, value in self.model_dump().items():
            if key.endswith("_mm") and abs(value * 1000 - round(value * 1000)) > 1e-6:
                raise ValueError(f"{key} requires a 1 um grid")
        if round(self.width_mm * 1000) % 2:
            raise ValueError("centering a board requires width on a 2 um grid")
        if self.clearance_mm <= 0.25:
            raise ValueError("OPENING_MARGIN: 0.25 mm registration allowance consumes clearance")
        if min(self.port_x_mm, 60 - self.port_x_mm) < 13:
            raise ValueError("J1_INTERFERENCE: require 13..47 mm for board screw access")
        return self

    @property
    def board_origin(self):
        return ((self.width_mm - 60) / 2, 6.0, self.wall_mm + 5)

    @property
    def lid_holes(self):
        a = self.wall_mm + 3.5
        return list(product((a, self.width_mm - a), (9, self.depth_mm - 9)))


def model(s: Enclosure):
    """Return one closed graph. All feature origins are local to their part."""
    f, parts, occs = {}, {}, {}

    def box(name, origin, size):
        f[name] = {"op": "box", "origin": origin, "size": size}
        return name

    def cylinder(name, origin, r, h):
        f[name] = {"op": "cylinder", "origin": origin, "radius": r, "height": h}
        return name

    def fuse(name, left, right):
        f[name] = {"op": "fuse", "left": left, "right": right}
        return name

    def cut(name, stock, tool):
        f[name] = {"op": "cut", "stock": stock, "tool": tool}
        return name

    def define(name, body, density):
        parts[name] = {"body": body, "density_kg_m3": density}

    def place(name, part, origin):
        occs[name] = {"part": part, "origin": origin}

    w, d, h, t, c = s.width_mm, s.depth_mm, s.height_mm, s.wall_mm, s.clearance_mm
    bx, by, bz = s.board_origin
    x = bx + s.port_x_mm
    z = bz + 1.6
    # The open notch admits a populated PCB vertically. The lid fills it above J1.
    base = cut(
        "tray",
        box("blank", [0, 0, 0], [w, d, h]),
        box("pocket", [t, t, t], [w - 2 * t, d - 2 * t, h]),
    )
    base = cut("open_port", base, box("notch", [x - 6 - c, -1, z - c], [12 + 2 * c, t + 2, h]))
    lid = fuse(
        "lid_with_tab",
        box("cover", [0, 0, 0], [w, d, 2]),
        box("tab", [x - 6, 0, z + 6 + c - h], [12, t, h - z - 6 - c]),
    )
    pcb = box("substrate", [0, 0, 0], [60, 40, 1.6])
    screw = fuse(
        "screw", cylinder("shank", [0, 0, -6], 1.1, 6), cylinder("head", [0, 0, 0], 2.25, 1.6)
    )
    define("screw", screw, SCREW_DENSITY)
    for i, (u, v) in enumerate(PCB_HOLES):
        pcb = cut(f"drill_{i}", pcb, cylinder(f"pcb_tool_{i}", [u, v, -1], 1.5, 4))
        place(f"board_screw_{i}", "screw", [bx + u, by + v, z])
    for i, (u, v) in enumerate(s.lid_holes):
        lid = cut(f"clear_{i}", lid, cylinder(f"lid_tool_{i}", [u, v, -1], 1.5, 4))
        place(f"lid_screw_{i}", "screw", [u, v, h + 2])
    posts = [(bx + u, by + v, 5) for u, v in PCB_HOLES] + [(u, v, h - t) for u, v in s.lid_holes]
    for i, (u, v, length) in enumerate(posts):
        ring = cut(
            f"post_{i}",
            cylinder(f"boss_{i}", [u, v, t], 3, length),
            cylinder(f"pilot_{i}", [u, v, t - 1], 1.1, length + 2),
        )
        base = fuse(f"join_{i}", base, ring)
    define("base", base, DENSITY[s.material])
    define("lid", lid, DENSITY[s.material])
    define("pcb", pcb, PCB_DENSITY)
    define("connector", box("housing", [-6, -2, 0], [12, 14, 6]), CONNECTOR_DENSITY)
    define("chip", box("chip_body", [-1, -0.625, 0], [2, 1.25, 0.6]), CHIP_DENSITY)
    place("base", "base", [0, 0, 0])
    place("lid", "lid", [0, 0, h])
    place("pcb", "pcb", [bx, by, bz])
    place("j1", "connector", [x, 0, z])
    for ref, offset, *_ in RESISTORS:
        place(ref, "chip", [x + offset, by + 14, z])
    return {"version": "model.v1", "unit": "mm", "features": f, "parts": parts, "occurrences": occs}


def estimates(s: Enclosure):
    """Independent shape integrals and a steady, isothermal outer-surface heat balance."""
    w, d, h, t, c = s.width_mm, s.depth_mm, s.height_mm, s.wall_mm, s.clearance_mm
    z = t + 6.6
    tray = w * d * h - (w - 2 * t) * (d - 2 * t) * (h - t) - (12 + 2 * c) * t * (h - z + c)
    posts = 4 * pi * (3**2 - 1.1**2) * (h - t + 5)
    lid = (w * d - 4 * pi * 1.5**2) * 2 + 12 * t * (h - z - 6 - c)
    volumes = {
        "base": tray + posts,
        "lid": lid,
        "pcb": (60 * 40 - 4 * pi * 1.5**2) * 1.6,
        "connector": 12 * 14 * 6,
        "chip": 2 * 1.25 * 0.6,
        "screw": pi * (6 * 1.1**2 + 1.6 * 2.25**2),
    }
    mass_g = (
        (tray + posts + lid) * DENSITY[s.material]
        + volumes["pcb"] * PCB_DENSITY
        + volumes["connector"] * CONNECTOR_DENSITY
        + 2 * volumes["chip"] * CHIP_DENSITY
        + 8 * volumes["screw"] * SCREW_DENSITY
    ) * 1e-6
    r = DIVIDERS[s.divider]
    sense = VIN / (2 + r / LOAD_OHM)
    watts = ((VIN - sense) ** 2 + sense**2) / r
    area = 2 * (w * d + (w + d) * (h + 2)) * 1e-6
    surface = s.ambient_c + (s.auxiliary_heat_w + watts) / (s.film_w_m2k * area)
    return {
        "part_mm3": volumes,
        "mass_g": mass_g,
        "surface_c": surface,
        "within_surface_limit": surface <= s.max_surface_c,
        "outer_area_m2": area,
        "resistors_w": watts,
        "sense_v": sense,
        "registration_margin_mm": c - 0.25,
        "lid_gap_over_connector_mm": h - z - 6,
    }


class Grid(Strict):
    widths_mm: list[float] = Field(default=[84, 88, 92, 96], min_length=1, max_length=16)
    depths_mm: list[float] = Field(default=[52, 54, 56, 58], min_length=1, max_length=16)
    heights_mm: list[float] = Field(default=[18, 20, 22, 24], min_length=1, max_length=16)
    walls_mm: list[float] = Field(default=[1.5, 2, 2.5, 3], min_length=1, max_length=16)

    @model_validator(mode="after")
    def check(self):
        count = 1
        for values in self.model_dump().values():
            if len(set(values)) != len(values):
                raise ValueError("duplicate grid value")
            count *= len(values)
        if count > 4096:
            raise ValueError("local grid limit is 4096 candidates")
        return self


def sweep(s: Enclosure, grid: Grid):
    """Enumerate at the pinned material, interface and environment."""
    rows = []
    count = 0
    for w, d, h, t in product(grid.widths_mm, grid.depths_mm, grid.heights_mm, grid.walls_mm):
        count += 1
        dims = {"width_mm": w, "depth_mm": d, "height_mm": h, "wall_mm": t}
        trial = Enclosure.model_validate(s.model_dump() | dims)
        result = estimates(trial)
        if result["within_surface_limit"]:
            rows.append(
                {"dimensions": dims, "mass_g": result["mass_g"], "surface_c": result["surface_c"]}
            )
    front = []
    for row in sorted(rows, key=lambda r: (r["mass_g"], r["surface_c"])):
        if not front or row["surface_c"] < front[-1]["surface_c"]:
            front.append(row)
    return {
        "evaluated": count,
        "grid": grid.model_dump(),
        "feasible": len(rows),
        "front": front[:64],
        "front_count": len(front),
        "selected": front[0] if front else None,
        "fidelity": "ideal volumes and uniform external convection only",
    }

"""Bind assembly mass properties and external duty to actual panel and attachment geometry."""

import json
import math
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import worker
from .packages import save, sha
from .requirements import Check
from .study import digest
from .validation import Strict

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")]
Vector = Annotated[
    list[Annotated[float, Field(ge=-10000, le=10000)]], Field(min_length=3, max_length=3)
]
Positive = Annotated[float, Field(gt=0, le=1e6)]


class Payload(Strict):
    mass_g: Positive
    center_mm: Vector = Field(
        description="In the unrotated footprint including margins, measured up from the top of the panel"
    )


class PointForce(Strict):
    device: Name
    force_n: Vector
    offset_mm: Vector = Field(description="From this device's center of mass in assembly axes")


class ServiceLoad(Strict):
    name: Name
    effective_g: Vector = Field(
        description="Total equivalent static body force per weight in assembly axes, including gravity"
    )
    forces: list[PointForce] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def valid(self):
        if math.hypot(*self.effective_g) > 100:
            raise ValueError("effective acceleration exceeds model range")
        if not any(self.effective_g) and not any(any(f.force_n) for f in self.forces):
            raise ValueError("empty load case")
        return self


class Connection(Strict):
    """External demand limits at one attachment. Values must be supplied for the actual joint."""

    max_shear_n: Positive | None = None
    max_lift_n: Positive | None = None
    min_clamp_n: Positive | None = None
    min_friction: float | None = Field(default=None, gt=0, le=3)
    min_contact_diameter_mm: float | None = Field(default=None, gt=0, le=8)
    max_panel_bearing_mpa: Positive | None = None

    @model_validator(mode="after")
    def pairs(self):
        if self.min_friction and not self.min_clamp_n:
            raise ValueError("friction requires minimum retained clamp force")
        if self.max_panel_bearing_mpa and not self.min_contact_diameter_mm:
            raise ValueError("bearing requires a minimum effective contact diameter")
        return self


class PanelMaterial(Strict):
    young_mpa: float = Field(ge=100, le=300000)
    poisson: float = Field(ge=0, le=0.49)
    max_stress_mpa: Positive | None = None


class Service(Strict):
    loads: list[ServiceLoad] = Field(min_length=1, max_length=4)
    materials: dict[Literal["6061_t6", "clear_pc"], PanelMaterial] = Field(
        min_length=1, max_length=2
    )
    payloads: dict[Name, Payload] = Field(default_factory=dict, max_length=4)
    limits: dict[Name, Connection] = Field(default_factory=dict, max_length=5)
    single_loss: Literal["none", "devices", "frame", "all"] = "none"
    save_all_fields: bool = Field(
        default=False,
        description="Save nodal motion and element stresses for every state. Otherwise record intact and peak bending, motion and stress fields.",
    )
    max_panel_bend_mm: Positive
    max_device_motion_mm: Positive | None = None
    max_total_mass_g: Positive | None = None

    @model_validator(mode="after")
    def distinct(self):
        if len({a.name for a in self.loads}) != len(self.loads):
            raise ValueError("duplicate service case")
        return self

    def release(self, key):
        return self.single_loss in ("all", "frame" if key == "frame" else "devices")

    def validate_task(self, task):
        if task.kind == "install_instruments.v1":
            material = task.panel_material
            diameter = {"frame": 4}
            names = {f"unit_{i + 1}" for i in range(task.site.channels)}
            diameter.update({k: 4 for k in names})
            if self.payloads:
                raise ValueError("installed mass comes from CAD")
        elif task.kind == "mount_equipment.v1":
            material = task.material
            footprints = task.resolve()
            names = {d.id for d in footprints}
            diameter = {"frame": 4, **{d.id: min(h.shank_mm for h in d.mounts) for d in footprints}}
            if set(self.payloads) != names:
                raise ValueError("supply one payload mass and center per device")
            for d in footprints:
                x, y, z = self.payloads[d.id].center_mm
                if not (0 <= x <= d.width_mm and 0 <= y <= d.depth_mm and 0 <= z <= 1200):
                    raise ValueError("center lies outside the device footprint")
                free = [[h.x_mm, h.y_mm] for h in d.mounts]
                for j in range(-1, len(free) if self.release(d.id) else 0):
                    points = [p for i, p in enumerate(free) if i != j]
                    if not restrained(points):
                        raise ValueError(
                            f"{d.id} has an unrestrained rotation with this loss policy"
                        )
        else:
            raise ValueError("service requires installed instruments or an equipment plate")
        if (
            set(self.limits) - {"frame"} | {f.device for v in self.loads for f in v.forces}
        ) - names:
            raise ValueError("unknown service attachment")
        if any((v.min_contact_diameter_mm or 0) > diameter[k] for k, v in self.limits.items()):
            raise ValueError("claimed contact exceeds modeled shank")
        needed = {"clear_pc", "6061_t6"} if material == "either" else {material}
        if needed - set(self.materials):
            raise ValueError("supply properties for all eligible sheet materials")

    def trial_order(self, choices):
        """Test one design from each gauge before spending budget on a second in the same gauge."""
        seen = Counter()

        def key(c):
            sku = c.parameters.get("sheet_sku") or c.parameters["sheet"]["sku"]
            group = (sku, c.parameters.get("rail_bolts", 0))
            seen[group] += 1
            return seen[group]

        return sorted(choices, key=key)


def restrained(points):
    if len(points) < 3:
        return False
    x, y = points[0]
    return any(
        abs((a - x) * (d - y) - (b - y) * (c - x)) > 1e-4
        for a, b in points[1:]
        for c, d in points[2:]
    )


def bodies_from_cad(prop, placements):
    remaining = {k for k in prop["occurrences"] if k != "plate" and not k.startswith("frame_")}
    bodies = {}
    for p in placements:
        label = p["id"]
        ids = sorted(k for k in remaining if k.startswith(label + "_"))
        remaining.difference_update(ids)
        entries = [prop["occurrences"][key] for key in ids]
        mass = sum(r["mass_g"] for r in entries)
        if mass <= 0:
            raise ValueError("empty rigid assembly")
        bodies[label] = {
            "mass_g": mass,
            "center_mm": [
                sum(r["mass_g"] * r["center_mm"][i] for r in entries) / mass for i in range(3)
            ],
            "occurrences": ids,
        }
    if remaining:
        raise ValueError("unassigned occurrences")
    return bodies


def external_body(p, load, t):
    x, y, z = load.center_mm
    w, d = p["width_mm"], p["depth_mm"]
    x, y = {0: (x, y), 90: (w - y, x), 180: (w - x, d - y), 270: (y, d - x)}[p["rotation_deg"]]
    return {
        "mass_g": load.mass_g,
        "center_mm": [x + p["x_mm"], y + p["y_mm"], z + t],
        "occurrences": [],
    }


def prepare_case(root, spec):
    def read(name):
        return json.loads((root / name).read_text())

    p = read("layout.json")
    props = read("properties.json")
    inspection = read("inspection.json")
    if inspection["step_sha256"] != sha(root / "part-plate.step") or inspection[
        "layout_sha256"
    ] != digest(p):
        raise ValueError("unverified service panel")
    sheet = p["sheet"]
    t = sheet["thickness_mm"]
    panel = props["occurrences"]["plate"]
    cad = not spec.payloads
    placements = p["placements"]
    if cad:
        installation = read("installation.json")
        if installation["assembly_step_sha256"] != sha(root / "assembly.step"):
            raise ValueError("wrong installed assembly")
        bodies = bodies_from_cad(props, placements)
    else:
        bodies = {v["id"]: external_body(v, spec.payloads[v["id"]], t) for v in placements}
    axes = []
    counts = Counter()
    for hole in p["holes"]:
        key = hole["device"]
        limit = spec.limits.get(key, Connection())
        if (limit.min_contact_diameter_mm or 0) > hole["shank_mm"]:
            raise ValueError("claimed contact exceeds modeled shank")
        name = f"{key}_joint_{counts[key]}"
        counts[key] += 1
        xy = [hole["x_mm"], hole["y_mm"]]
        if cad and (key != "frame" or p.get("rail_bolts")):
            bolt = props["occurrences"][name + "_bolt"]
            if math.dist(bolt["center_mm"][:2], xy) > 1e-5:
                raise ValueError("misplaced device joint")
        axes.append({"id": name, "group": key, "xy": xy, "diameter_mm": hole["diameter_mm"]})
    total = panel["mass_g"] + sum(b["mass_g"] for b in bodies.values())
    host = sum(v["mass_g"] for k, v in props["occurrences"].items() if k.startswith("frame_"))
    if cad and not math.isclose(total + host, props["mass_g"], rel_tol=1e-8):
        raise ValueError("incomplete assembly mass")
    files = [
        "assembly.step",
        "part-plate.step",
        "properties.json",
        "layout.json",
        "inspection.json",
    ]
    if cad:
        files.append("installation.json")
    return {
        "version": "panel_service.v1",
        "sha256": {name: sha(root / name) for name in files},
        "source": "assembly" if cad else "supplied_payloads",
        "duty": spec.model_dump(),
        "bodies": bodies,
        "mass_g": total + host,
        "host_g": host,
        "supported_mass_g": total,
        "panel": panel,
        "axes": axes,
        "sheet": sheet,
        "width_mm": p["width_mm"],
        "depth_mm": p["depth_mm"],
        "parameters": {
            "area_mm2": p["width_mm"] * p["depth_mm"]
            - sum(math.pi * (h["diameter_mm"] / 2) ** 2 for h in p["holes"]),
            "thickness_mm": t,
        },
    }


def run_service(root, spec, built):
    case = prepare_case(root, spec)
    save(root, "service.json", case)
    worker("service_fea", root)
    result = json.loads((root / "response.json").read_text())
    if result["case_sha256"] != sha(root / "service.json"):
        raise ValueError("wrong service result")
    built["service"] = result["summary"]
    return [Check(row["metric"], row["actual"], row["limit"]) for row in built["service"]["checks"]]

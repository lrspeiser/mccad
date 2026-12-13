"""Independent equal-stiffness bolt-group calculation and fixed-hole reaction comparison."""

from math import hypot, pi

from pydantic import Field, model_validator

from .requirements import Check
from .validation import Strict


class JointLimits(Strict):
    max_fastener_force_n: float | None = Field(default=None, gt=0, le=1e6)
    effective_shear_area_mm2: float | None = Field(
        default=None,
        gt=0,
        le=4 * pi,
        description="Verified net area at shear plane. Omit when thread geometry is unknown.",
    )
    max_fastener_shear_mpa: float | None = Field(default=None, gt=0, le=1e4)
    max_plate_bearing_mpa: float | None = Field(default=None, gt=0, le=1e4)
    min_retained_clamp_n: float | None = Field(default=None, gt=0, le=1e6)
    min_slip_coefficient: float | None = Field(default=None, gt=0, le=3)
    require_no_slip: bool = False
    check_anchor_loss: bool = False

    @model_validator(mode="after")
    def paired(self):
        if self.max_fastener_shear_mpa and not self.effective_shear_area_mm2:
            raise ValueError("supply net shear area for a shear stress limit")
        if (self.min_retained_clamp_n is None) != (self.min_slip_coefficient is None) or (
            self.require_no_slip and self.min_retained_clamp_n is None
        ):
            raise ValueError("slip requires both retained clamp and slip coefficient")
        return self


def group(anchors, point, load):
    """Reactions on the plate from identical in-plane point supports. N and mm."""
    n = len(anchors)
    x, y = (sum(p[i] for p in anchors) / n for i in range(2))
    fx, fy = load
    moment = (point[0] - x) * fy - (point[1] - y) * fx
    radii = [(a - x, b - y) for a, b in anchors]
    polar = sum(dx**2 + dy**2 for dx, dy in radii)
    if not polar and abs(moment) > 1e-8:
        return {"status": "unrestrained_moment", "moment_nmm": moment}
    k = moment / polar if polar else 0
    forces = [[-fx / n + k * dy, -fy / n - k * dx] for dx, dy in radii]
    residual = [sum(v[i] for v in forces) + load[i] for i in (0, 1)]
    error = moment + sum(
        dx * vy - dy * vx for (dx, dy), (vx, vy) in zip(radii, forces, strict=True)
    )
    if hypot(*residual) > 1e-6 or abs(error) > 1e-5:
        raise ArithmeticError("bolt group out of balance")
    return {
        "status": "balanced",
        "center_mm": [x, y],
        "moment_nmm": moment,
        "support_n": forces,
        "peak_n": max(hypot(*f) for f in forces),
    }


def joint_report(spec, fit, analysis):
    limits = spec.joint_limits
    anchors = [a.xy for a in spec.anchors]
    checks = []
    cases = []
    missing = analysis.get("missing_anchors", [])
    if limits.check_anchor_loss and [r["missing"] for r in missing] != [
        f"screw_{i}" for i in range(len(anchors))
    ]:
        raise ValueError("missing anchor analysis incomplete")
    for i, load in enumerate(spec.loads):
        f = [load.fx_n, load.fy_n]
        model = group(anchors, load.xy, f)
        lost = []
        for j in range(len(anchors)):
            fallback = group(anchors[:j] + anchors[j + 1 :], load.xy, f)
            if limits.check_anchor_loss:
                fallback["released_hole"] = {
                    mesh: missing[j][mesh]["cases"][i] for mesh in ("coarse", "fine")
                }
            lost.append({"missing": f"screw_{j}", **fallback})
        holes = []
        for j, pos in enumerate(spec.sites):
            anchor = j < len(anchors)
            if not anchor and j != len(anchors) + i:
                continue
            sources = {"point_supports": model["support_n"][j] if anchor else f}
            couples = {}
            if anchor:
                for mesh in ("coarse", "fine"):
                    r = analysis[mesh]["cases"][i]["anchors"][j]
                    if r["center_mm"] != pos.xy:
                        raise ValueError("mismatched anchor")
                    sources[mesh] = r["reaction_n"]
                    couples[mesh] = r["local_moment_nmm"]
            if anchor and limits.check_anchor_loss:
                for k, scenario in enumerate(missing):
                    if k == j:
                        continue
                    for mesh in ("coarse", "fine"):
                        r = scenario[mesh]["cases"][i]["anchors"][j - int(j > k)]
                        if r["center_mm"] != pos.xy:
                            raise ValueError("mismatched released anchor")
                        sources[f"loss_{k}_{mesh}"] = r["reaction_n"]
                        couples[f"loss_{k}_{mesh}"] = r["local_moment_nmm"]
            forces = {name: hypot(*v) for name, v in sources.items()}
            if anchor and limits.check_anchor_loss:
                for k, row in enumerate(lost):
                    if k != j and row["status"] == "balanced":
                        forces["loss_" + str(k)] = hypot(*row["support_n"][j - int(j > k)])
            demand = max(forces.values())
            fit_row = fit["interfaces"][j]
            d = fit_row["shank_mm"]
            area = pi * d**2 / 4
            if limits.effective_shear_area_mm2 and limits.effective_shear_area_mm2 > area + 1e-5:
                raise ValueError("net shear area exceeds the measured shank area")
            shear = (
                demand / limits.effective_shear_area_mm2
                if limits.effective_shear_area_mm2
                else None
            )
            bearing = demand / (d * fit["thickness_mm"])
            slip = (
                limits.min_slip_coefficient * limits.min_retained_clamp_n
                if limits.min_slip_coefficient
                else None
            )
            row = {
                "id": f"screw_{j}",
                "role": "anchor" if anchor else "load_port",
                **fit_row,
                "vectors_n": sources,
                "fixed_hole_couples_nmm": couples,
                "force_estimates_n": forces,
                "screen_force_n": demand,
                "gross_shank_shear_mpa": demand / area,
                "net_shear_mpa": shear,
                "plate_bearing_mpa": bearing,
                "friction_limit_n": slip,
                "slip_screen": (
                    "unknown" if slip is None else "within_input" if demand <= slip else "exceeded"
                ),
            }
            holes.append(row)
            for mode, actual, limit in [
                ("force_n", demand, limits.max_fastener_force_n),
                ("shear_mpa", shear, limits.max_fastener_shear_mpa),
                ("bearing_mpa", bearing, limits.max_plate_bearing_mpa),
                ("slip_n", demand, slip if limits.require_no_slip else None),
            ]:
                if limit is not None:
                    checks.append(Check(f"load_{i}.screw_{j}." + mode, actual, limit))
        if limits.check_anchor_loss:
            # A single point cannot constrain in-plane rotation even with zero moment.
            checks.append(Check(f"load_{i}.remaining_anchors", len(anchors) - 1, 2, True))
        cases.append(
            {
                "load_n": f,
                "load_at_mm": load.xy,
                "group": model,
                "joints": holes,
                "one_anchor_removed": lost,
            }
        )
    return {
        "version": "joints.v1",
        "inputs": limits.model_dump(),
        "cases": cases,
        "hardware_qualified": False,
        "checks": [c.evidence() for c in checks],
        "scope": "Screen uses the largest resultant from equal-stiffness point anchors and two rigid-hole meshes. No friction credit for shear. Missing-anchor checks use the point model and both meshes with the corresponding hole unconstrained when requested. Otherwise only point sensitivity is shown.",
        "unverified": [
            "Actual fastener grade and shear plane",
            "Clamp retention and slip under vibration",
            "Bolt bending, axial tension, prying and pullout",
            "Fatigue, edge tear-out, preload scatter and local contact",
            "Fixed-hole couples are reported separately and cannot be converted to bolt capacities here.",
        ],
    }, checks


def point_checks(spec, thickness):
    """Reject impossible joint requirements before spending a STEP/FEA trial."""
    anchors = [a.xy for a in spec.anchors]
    limits = spec.joint_limits
    checks = []
    if limits.check_anchor_loss:
        checks.append(Check("remaining_anchors", len(anchors) - 1, 2, True))
    for i, load in enumerate(spec.loads):
        f = [load.fx_n, load.fy_n]
        groups = [anchors]
        if limits.check_anchor_loss and len(anchors) > 2:
            groups.extend(anchors[:j] + anchors[j + 1 :] for j in range(len(anchors)))
        peak = max(hypot(*f), *(group(a, load.xy, f)["peak_n"] for a in groups))
        if limits.max_fastener_force_n is not None:
            checks.append(Check(f"load_{i}.fastener_force_n", peak, limits.max_fastener_force_n))
        if limits.max_plate_bearing_mpa is not None:
            checks.append(
                Check(f"load_{i}.bearing_mpa", peak / (4 * thickness), limits.max_plate_bearing_mpa)
            )
        if limits.max_fastener_shear_mpa is not None:
            checks.append(
                Check(
                    f"load_{i}.fastener_shear_mpa",
                    peak / limits.effective_shear_area_mm2,
                    limits.max_fastener_shear_mpa,
                )
            )
        if limits.require_no_slip:
            checks.append(
                Check(
                    f"load_{i}.slip_n",
                    peak,
                    limits.min_retained_clamp_n * limits.min_slip_coefficient,
                )
            )
    return checks

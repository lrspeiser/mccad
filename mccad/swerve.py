"""WCP X2 standard bottom-mount chassis. Millimetres, +Z up, robot forward +Y."""

import json
from functools import lru_cache
from itertools import product
from math import pi

from .api import worker
from .packages import save
from .requirements import Candidate, Check, Requirement
from .revisions import Custom
from .sequence import assemble
from .swerve_brief import SwerveInputs
from .swerve_stock import TUBES, order

INCH = 25.4
W = 25.4
H = 50.8
PLATE = 3.175
BORE = 5.30
PITCH = 12.7
ARM = [63.5 + i * PITCH for i in range(5)]
HOLES = [(v, PITCH) for v in ARM] + [(PITCH, v) for v in ARM]
R = 12.7
ELBOW = 38.1
L = 127
Z = 101.60  # rolling plane to top of mounting flange
SCREW = 4.826
LENGTH = 63.5
HEAD = 9.5
HEAD_H = 2.6
OFFSET = 88.9
DRIVE = (54 / 12) * (18 / 38) * (45 / 15)
ROTATIONS = [
    [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    [[0, -1, 0], [1, 0, 0], [0, 0, 1]],
    [[-1, 0, 0], [0, -1, 0], [0, 0, 1]],
    [[0, 1, 0], [-1, 0, 0], [0, 0, 1]],
]
CORNERS = ("rl", "rr", "fr", "fl")


def corners(p):
    w, d = p["width_mm"], p["depth_mm"]
    return dict(zip(CORNERS, [(0, 0), (w, 0), (w, d), (0, d)], strict=True))


def axes(p):
    result = {}
    for (key, (x, y)), rot in zip(corners(p).items(), ROTATIONS, strict=True):
        a, b = [sum(row[:2]) * OFFSET + v for row, v in zip(rot[:2], (x, y))]
        # WCP STEP is Y-up, positive Z toward the rear at RL.
        result[key] = {
            "origin": [round(a, 3), round(b, 3), Z - PLATE],
            "rotation": [[r[0], r[2], -r[1]] for r in rot],
            "forward_m": round((b - p["depth_mm"] / 2) / 1000, 7),
            "left_m": round((p["width_mm"] / 2 - a) / 1000, 7),
        }
    return result


def blanks(p):
    result = {}
    for name, length, inset in [("cross", p["width_mm"], 0), ("side", p["depth_mm"] - 2 * W, W)]:
        left = [x - inset for x in ARM]
        result[name] = (
            round(length, 3),
            [(round(x, 3), PITCH) for x in left + [length - x for x in left[::-1]]],
        )
    return result


def bare(p):
    features, parts, occ, frames = {}, {}, {}, {}
    t = p["wall_mm"]

    def box(name, origin, size):
        features[name] = {"op": "box", "origin": origin, "size": size}

    def cut(name, stock, tool):
        features[name] = {"op": "cut", "stock": stock, "tool": tool}
        return name

    def cylinder(name, x, y, z, d, h):
        features[name] = {"op": "cylinder", "origin": [x, y, z], "radius": d / 2, "height": h}

    def drill(name, stock, holes):
        for i, (x, y) in enumerate(holes):
            k = f"{name}_drill_{i}"
            cylinder(k, x, y, -1, BORE, H + 2)
            stock = cut(f"{name}_bore_{i}", stock, k)
        parts[name] = {"body": stock, "density_kg_m3": 2700}

    for name, (length, holes) in blanks(p).items():
        box(name + "_raw", [0, 0, 0], [length, W, H])
        box(name + "_void", [-1, t, t], [length + 2, W - 2 * t, H - 2 * t])
        drill(name, cut(name + "_tube", name + "_raw", name + "_void"), holes)
    features["corner_stock"] = {
        "op": "extrude",
        "profile": [[0, 0], [L, 0], [L, W], [ELBOW, W], [ELBOW, ELBOW], [W, ELBOW], [W, L], [0, L]],
        "z": 0,
        "height": PLATE,
    }
    cylinder("inside", ELBOW, ELBOW, -1, 2 * R, PLATE + 2)
    drill("gusset", cut("corner", "corner_stock", "inside"), HOLES)
    cylinder("shaft", 0, 0, -LENGTH, SCREW, LENGTH)
    cylinder("head", 0, 0, 0, HEAD, HEAD_H)
    features["screw"] = {"op": "fuse", "left": "head", "right": "shaft"}
    parts["screw"] = {"body": "screw", "density_kg_m3": 7850}
    for i, (name, (x, y)) in enumerate(corners(p).items()):
        frames[name] = {"origin": [x, y, Z], "rotation": ROTATIONS[i]}

        def place(k, part, u, v, z, name=name):
            occ[name + "_" + k] = {"part": part, "frame": name, "origin": [u, v, z]}

        if i % 2 == 0:
            place("rail", "cross", 0, 0, 0)
        else:
            place("rail", "side", W, 0, 0)
        place("gusset", "gusset", 0, 0, H)
        for n, (u, v) in enumerate(HOLES):
            place("bolt_" + str(n), "screw", u, v, H + PLATE)
    return {
        "version": "model.v1",
        "unit": "mm",
        "features": features,
        "parts": parts,
        "occurrences": occ,
        "frames": frames,
    }


def model(p):
    graph = bare(p)
    if p.get("outfit"):
        from .outfit import integrated

        return integrated(graph, p)
    return graph


def sequence(plan, p):
    stack = lambda names, dz, delay: (names, (0, 0, dz), delay, 0)
    stages = [
        ("Cross rails", 0.2, 1.7, [stack([["rl_rail"], ["fr_rail"]], 240, 0.5)]),
        ("Side rails", 1.7, 3.2, [stack([["rr_rail"], ["fl_rail"]], 220, 0.42)]),
        ("Corner gussets", 3.2, 4.8, [stack([[c + "_gusset"] for c in CORNERS], 210, 0.65)]),
        (
            "Mounting screws",
            9.4,
            12.4,
            [
                stack(
                    [[f"{c}_bolt_{i}" for c in CORNERS] for i in [0, 5, 4, 9, 2, 7, 1, 6, 3, 8]],
                    135,
                    1.8,
                )
            ],
        ),
    ]
    if p.get("outfit"):
        from .outfit import timeline

        stages.extend(timeline(plan))
    duration = 34 if p.get("payload") else 29 if p.get("outfit") else 16
    seq = assemble(plan, stages, duration)
    seq["module_tracks"] = {
        key: {
            "start_s": 5 + 0.61 * i,
            "end_s": 7.42 + 0.61 * i,
            "from_mm": [0, 0, -275],
            "spin_turns": 0,
            "pose": axes(p)[key],
        }
        for i, key in enumerate(CORNERS)
    }
    seq["stages"].insert(3, {"title": "WCP X2 tube mounts", "start_s": 5, "end_s": 9.25})
    return seq


@lru_cache(maxsize=64)
def bolt_group(force):
    # In-plane elastic bolt group. Worst force direction by 2x2 singular value.
    import numpy as np

    J = np.array([[0.0, -1.0], [1.0, 0.0]])
    cases = []
    for lost in [None, *range(len(HOLES))]:
        ids = [i for i in range(len(HOLES)) if i != lost]
        pts = np.array(HOLES)[ids]
        center = pts.mean(axis=0)
        r = pts - center
        moment = J @ (np.array([OFFSET, OFFSET]) - center)
        polar = (r * r).sum()
        maps = [np.eye(2) / len(pts) + np.outer(J @ arm, moment) / polar for arm in r]
        peaks = [float(np.linalg.norm(m, 2) * force) for m in maps]
        cases.append(
            {"removed": lost, "critical": ids[peaks.index(max(peaks))], "peak_n": max(peaks)}
        )
    return cases


def estimate_mass(p):
    t = p["wall_mm"]
    cut = pi * (BORE / 2) ** 2
    tube = sum(
        (W * H - (W - 2 * t) * (H - 2 * t)) * length - 20 * t * cut
        for length, _ in blanks(p).values()
    )
    plate = (L * W * 2 - W**2 + (1 - pi / 4) * R**2 - 10 * cut) * PLATE
    screw = pi / 4 * (SCREW**2 * LENGTH + HEAD**2 * HEAD_H)
    return ((2 * tube + 4 * plate) * 2700 + 40 * screw * 7850) * 1e-6


def stress(spec, p):
    t = p["wall_mm"]
    span = max(l for l, _ in blanks(p).values())
    # Apply the reduced section at a pair of drilled walls to the entire span.
    inertia = (W * H**3 - (W - 2 * t) * (H - 2 * t) ** 3 - BORE * (H**3 - (H - 2 * t) ** 3)) / 12
    force = spec.rail_point_load_n
    cases = bolt_group(spec.module_lateral_n)
    peak = max(row["peak_n"] for row in cases)
    return {
        "span_mm": span,
        "net_i_mm4": inertia,
        "point_load_n": force,
        "elastic_modulus_mpa": 69000,
        "bend_mpa": force * span * H / (8 * inertia),
        "sag_mm": force * span**3 / (48 * 69000 * inertia),
        "lateral_n": spec.module_lateral_n,
        "load_cases": cases,
        "peak_n": peak,
        "nominal_shank_shear_mpa": peak / (pi * (SCREW / 2) ** 2),
        "single_wall_bearing_mpa": peak / (SCREW * t),
    }


def replay(inputs, graph, candidate=None):
    """Reattach shop data only when the compiled graph exactly matches a passing trial."""
    from .revisions import compile_model

    task = Swerve.model_validate(inputs.model_dump())
    for trial in task.candidates():
        if candidate is not None and trial.id != candidate:
            continue
        if (
            all(c.evidence()["passed"] for c in trial.checks)
            and compile_model(model(trial.parameters))["model"] == graph
        ):
            return task, trial
    raise ValueError("Frame and swerve requirement disagree. Resynthesize or detach the brief.")


class Swerve(SwerveInputs, Requirement):
    objectives = ("frame_mass_g", "tube_purchase_usd")
    compare_by = ("tube",)
    architecture_key = "tube"
    limitations = (
        "Bottom-mounted WCP X2 or X2i tube pattern. Frame STEP and mass include four drilled tubes, four gussets and forty cylindrical screw envelopes. Purchased module mass is excluded.",
        "Independent illustrative static loads. Simply supported rail with reduced section throughout and elastic equal-stiffness bolt group with one screw removed in turn. No load path between these cases.",
        "No thread root, pullout, preload, crush, joint slip, overturning, impact, fatigue or whole chassis qualification. Inspect real hardware, tolerances and steering before use.",
        "No wiring, battery, deck, controller, bumpers or game compliance review. The vendor model shows one wheel pose. Drive constants need calibration.",
    )

    def candidates(self):
        if not self.payload:
            yield from self.frame_trials(self.width_in, self.depth_in)
            return
        from .outfit import added_mass
        from .payload import checks, options

        def dimensions(minimum, limit):
            return [half / 2 for half in range(int(2 * (minimum or 26)), int(2 * limit) + 1)]

        for width, depth in product(
            dimensions(self.min_width_in, self.width_in),
            dimensions(self.min_depth_in, self.depth_in),
        ):
            if width + depth > 55:
                continue
            for base in self.frame_trials(width, depth):
                for entry in options(self.payload):
                    p = base.parameters | {"payload": entry}
                    mass = estimate_mass(p) + added_mass(p)
                    yield Candidate(
                        p,
                        [
                            Check("fitted_mass_g", mass, self.max_mass_g),
                            *base.checks[1:],
                            *checks(entry, Z),
                        ],
                        (mass, base.score[1]),
                    )

    def frame_trials(self, width_in, depth_in):
        for sku, (wall, cents) in TUBES.items():
            p = {
                "width_mm": round(width_in * INCH, 3),
                "depth_mm": round(depth_in * INCH, 3),
                "wall_mm": wall,
                "tube": sku,
            }
            if self.module != "x2":
                p["module"] = self.module
            if self.outfit:
                p["outfit"] = True
                if self.low_profile:
                    p["low_profile"] = True
                    if self.battery_offset_y_mm:
                        p["battery_offset_y_mm"] = self.battery_offset_y_mm
            load = stress(self, p)
            mass = estimate_mass(p)
            checks = [
                Check("frame_mass_g", mass, self.max_mass_g),
                Check("sag_mm", load["sag_mm"], self.max_sag_mm),
                Check("bend_mpa", load["bend_mpa"], self.max_bend_mpa),
                Check(
                    "nominal_shank_shear_mpa",
                    load["nominal_shank_shear_mpa"],
                    self.max_shank_shear_mpa,
                ),
                Check(
                    "single_wall_bearing_mpa",
                    load["single_wall_bearing_mpa"],
                    self.max_single_wall_bearing_mpa,
                ),
            ]
            if self.outfit:
                from .outfit import added_mass

                mass += added_mass(p)
                checks[0] = Check("fitted_mass_g", mass, self.max_mass_g)
                checks.extend(
                    [
                        Check("minimum_width_in", width_in, 26, True),
                        Check("minimum_depth_in", depth_in, 26, True),
                        Check("perimeter_in", 2 * (width_in + depth_in), 110),
                    ]
                )
            yield Candidate(p, checks, (mass, cents * 4 / 100))

    def source(self, trial):
        return Custom(
            kind="custom.v1",
            graph=model(trial.parameters),
            swerve=SwerveInputs.model_validate(self.model_dump()),
            swerve_candidate=trial.id if self.payload else None,
        )

    def verify(self, root, trial, built):
        from .swerve_shop import issue

        p = trial.parameters
        load = stress(self, p)
        save(root, "design.json", p)
        scope = list(self.limitations)
        if self.outfit:
            from .outfit import LIMITS

            scope = LIMITS
        save(root, "loads.json", load | {"scope": scope})
        plan = json.loads((root / "plan.json").read_text())
        save(root, "sequence.json", sequence(plan, p))
        buy = {} if self.outfit else order(root, p)
        save(
            root,
            "drive.json",
            {
                "axes": axes(p),
                "nominal_wheel_diameter_m": 0.1016,
                "drive_motor_per_wheel": DRIVE,
                "steer_motor_per_turn": 12.1,
                "coordinates": "CAD +Y forward, -X left, +Z up. Positions in metres from frame center. RL, RR, FR, FL as viewed by the driver facing forward.",
                "scope": "Kinematic inputs only. Measure rolling radius, zero, coupling, inversions and device IDs on hardware.",
            },
        )
        if self.outfit:
            from .outfit_parts import budget
            from .outfit_shop import release

            masses = json.loads((root / "properties.json").read_text())["occurrences"]
            mass_budget = budget(masses)
            save(root, "mass-budget.json", mass_budget)
            shop = release(root, p, buy, load, mass_budget)
            frame_mass = sum(
                v["mass_g"]
                for v in masses.values()
                if v["part"] in ("cross", "side", "gusset", "screw")
            )
        else:
            shop = issue(root, p, buy, load)
        checks = [
            Check(
                "modeled_mass_error_g" if self.outfit else "frame_mass_error_g",
                abs(built["mass_g"] - trial.score[0]),
                1e-4,
            ),
            Check("mount_axis_error_mm", shop["max_axis_error_mm"], 1e-4),
            Check("thread_projection_mm", LENGTH - H - PLATE - 2 * PLATE, 0, True),
        ]
        vendor = None
        if self.include_vendor_step:
            worker("swerve_vendor", root, "export", timeout_s=900 if self.payload else None)
            worker("swerve_vendor", root, "readback")
            report = json.loads((root / "vendor-fit.json").read_text())
            vendor = {
                k: report[k]
                for k in (
                    "step_verified_solids",
                    "thread_overlaps",
                    "unexpected",
                    "sweep_clearance_mm",
                )
            }
            if "ground" in report:
                vendor["ground"] = report["ground"]
            checks.extend(
                [
                    Check("module_clashes", len(vendor["unexpected"]), 0),
                    Check("sweep_clearance_mm", vendor["sweep_clearance_mm"], 0.001, True),
                ]
            )
        built["swerve"] = {
            "purchase": buy,
            "drive_file": "drive.json",
            "frame_mass_g": frame_mass if self.outfit else built["mass_g"],
            "shop": shop,
            "load_screen": load,
            "vendor": vendor,
            "hardware_qualified": False,
        }
        if self.outfit:
            built["swerve"]["fitted_mass_g"] = built["mass_g"]
            built["swerve"]["mass_budget"] = mass_budget
            checks.extend(
                [
                    Check("starter_bumper_height_mm", shop["zone_margin_mm"], 0, True),
                    Check("battery_support_sag_mm", shop["brace_sag_mm"], 1),
                ]
            )
        if self.payload:
            from .payload import checks as payload_checks
            from .payload import load_cases

            payload = p["payload"]
            if not self.include_vendor_step:
                worker("robot_assets", root)
            viewer = json.loads((root / "viewer-check.json").read_text())
            evidence = load_cases(payload, Z) | {
                "payload_mass_g": masses["cargo_reference"]["mass_g"],
                "unloaded_modeled_mass_g": built["mass_g"] - masses["cargo_reference"]["mass_g"],
                "loaded_modeled_mass_g": built["mass_g"],
                "axis_error_mm": shop["cargo_mount_axis_error_mm"],
                "viewer": "robot.glb",
                "viewer_occurrences": viewer["occurrences"],
                "files": {
                    "platform": "cargo_deck.dxf",
                    "lathe": "cargo-post.pdf",
                    "reference": "part-cargo_reference.step",
                },
            }
            save(root, "payload-check.json", evidence)
            built["swerve"]["payload"] = evidence
            checks.extend(
                [
                    Check("payload_mount_axis_error_mm", evidence["axis_error_mm"], 1e-4),
                    Check("viewer_bounds_mm", viewer["max_mesh_bounds_error_mm"], 0.5),
                    *payload_checks(payload, Z),
                ]
            )
        return checks

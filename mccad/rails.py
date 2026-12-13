"""Optional pair of drilled aluminum backing strips supplied by the host machine."""

from math import pi

from .joints import EAR_MM, NUT_MM, WASHER_MM

WIDTH = 12
GAUGE = 3
RHO = 2700
DRILL = 4.5


def points(width, depth, count):
    ends = [6, width - 6]
    # Preserve corner IDs when adding intermediate fasteners.
    centers = [*ends, *(round(6 + i * (width - 12) / (count - 1), 3) for i in range(1, count - 1))]
    return [(x, y) for x in centers for y in (6, depth - 6)]


def added_mass(site, count, stack):
    if not count:
        return 0
    area = site.spans[0] * WIDTH - count * pi * (DRILL / 2) ** 2
    return 2 * (area * GAUGE * RHO * 1e-6 + count * stack["mass_g"])


def add_rails(g, spec):
    # The 3 mm rail replaces the 3 mm flange in the grip. Both screw lengths match.
    if GAUGE != EAR_MM:
        raise ValueError("recompute host grip before changing rail gauge")
    width, depth = spec.site.spans
    t = spec.sheet.thickness_mm
    f = g["features"]
    occ = g["occurrences"]
    previous = "rail_blank"
    f[previous] = {"op": "box", "origin": [0, 0, 0], "size": [width, WIDTH, GAUGE]}
    for i, (x, y) in enumerate(points(width, depth, spec.rail_bolts)):
        if i % 2 == 0:
            tool = f"rail_tool_{i // 2}"
            name = f"rail_cut_{i // 2}"
            f[tool] = {
                "op": "cylinder",
                "origin": [x, WIDTH / 2, -1],
                "radius": DRILL / 2,
                "height": GAUGE + 2,
            }
            f[name] = {"op": "cut", "stock": previous, "tool": tool}
            previous = name
        name = f"frame_joint_{i}"
        g["frames"][name] = {"origin": [x, y, 0]}
        for label, part, z in (
            ("bolt", "m4_screw", t + WASHER_MM),
            ("upper", "m4_washer", t),
            ("lower", "m4_washer", -GAUGE - WASHER_MM),
            ("nut", "m4_nut", -GAUGE - WASHER_MM - NUT_MM),
        ):
            occ[f"{name}_{label}"] = {"frame": name, "part": part, "origin": [0, 0, round(z, 3)]}
    g["parts"]["rail"] = {"body": previous, "density_kg_m3": RHO}
    for j, y in enumerate((0, depth - WIDTH)):
        occ[f"frame_rail_{j}"] = {"part": "rail", "origin": [0, y, -GAUGE]}

"""Production of the fitted frame from local part coordinates. All dimensions in mm."""

from dataclasses import dataclass
from math import pi

from .swerve import BORE, ROTATIONS, H, W, Z, blanks
from .swerve import PLATE as T

LIMITS = [
    "Practice base. WCP X2/X2i tube mount. Systemcore fit is based on the public simplified CAD. Confirm production device, ports and season rules before drilling or wiring.",
    "Purchased devices, straps and hardware use nominal clearance envelopes. No routed wire solids, compressed fabric, strap buckles, terminals or insulation in the mass model.",
    "Model mass excludes the four vendor modules. Separate static beam and fastener screens do not qualify impacts, load sharing, tube crush, battery retention, fatigue or pullout.",
    "Confirm tool access, tolerance and actual bolt grip. Trial assemble, inspect the harness and test steering and retention without power before commissioning.",
]
PAN = Z - T
A = 6.35
NOTCH = 165.1
BACK = 19.05
FOAM = 63.5
BZ = 44.45
BH = 120.65
SIGNS = (-1, 1)
PDH = (-211.0, 0.0)
SC = (208.0, 0.0)
RADIO = (0.0, 217.0)
SWITCH = (0.0, -227.0)


@dataclass(frozen=True)
class EquipmentLayout:
    battery_y: float = 0
    brace_bolt_x: float = 106.7
    battery_depth: float = 80
    battery_height: float = 170
    strap_x: float = 42
    brace: float = 88.9
    radio_post: float = 152.4
    switch_post: float = 76.2

    @property
    def strap_y(self):
        return self.battery_depth / 2 + 7

    @property
    def sill_y(self):
        return self.battery_depth / 2 + 14.7


def cradle_brace(offset):
    distance = abs(offset)
    return 44 + distance if distance <= 14 else 24.4


def equipment(p):
    if p.get("low_profile"):
        # Keep supports inboard of the inverted motor pockets. Webbing runs
        # through the new pan slots and beneath both supports.
        return EquipmentLayout(
            battery_depth=170,
            battery_height=80,
            strap_x=50,
            battery_y=p.get("battery_offset_y_mm", 0),
            brace_bolt_x=132.1 if abs(p.get("battery_offset_y_mm", 0)) > 14 else 106.7,
            # Mirrored side rails need symmetric holes. Keep both tubes clear of
            # stop nuts and strap slots by moving them inboard for large shifts.
            brace=cradle_brace(p.get("battery_offset_y_mm", 0)),
            radio_post=38.1,
            switch_post=38.1,
        )
    return EquipmentLayout()


# Local X and Y are along each face. For each tube the short datum is the outside edge.
def mounts(p):
    layout = equipment(p)
    return {"cross": [-140, 0, 140], "side": [-140, -layout.brace, layout.brace, 140]}


def drill_map(p):
    w, d = p["width_mm"], p["depth_mm"]
    # name, size, height, cut-axis depth, holes, slots, order, material
    layout = equipment(p)
    jobs = {}

    def job(name, x, y, z, n, stock, depth=None):
        jobs[name] = {
            "name": name,
            "size": [x, y, z],
            "depth": depth or z,
            "holes": [],
            "slots": [],
            "count": n,
            "stock": stock,
        }

    def hole(name, x, y, diam, role, face="top"):
        jobs[name]["holes"].append([round(x, 3), round(y, 3), diam, role, face])

    def slot(name, x, y, l, b, reason):
        jobs[name]["slots"].append([round(x, 3), round(y, 3), l, b, reason])

    def pan(x, y, diam, role):
        hole("pan", w / 2 - A + x, d / 2 - A + y, diam, role)

    job("pan", w - 2 * A, d - 2 * A, T, 1, "AL36")
    for k, (length, points) in blanks(p).items():
        job(k, length, W, H, 2, p["tube"], 2 * p["wall_mm"])
        for x, y in points:
            hole(k, x, y, BORE, "X2")
        for dx in mounts(p)[k]:
            hole(k, length / 2 + dx, 12.7, BORE, "pan")
            for sign in SIGNS:
                if k == "cross":
                    pan(dx, sign * (d / 2 - 12.7), BORE, "rail")
                else:
                    pan(
                        sign * (w / 2 - 12.7),
                        dx,
                        BORE,
                        "rail and brace" if abs(dx) == layout.brace else "rail",
                    )
        for side in SIGNS:
            hole(k, length / 2 + side * 104, 25.4, 7, "bumper", "outside")
    job("brace", w - 2 * A, W, W, 2, "WCP-1022", 2 * T)
    job("endstop", 76.2, W, W, 2, "WCP-1022", 2 * T)
    job("sill", 50.8, W, W, 2, "WCP-1022", 2 * T)
    for sign in SIGNS:
        hole("brace", w / 2 - A + sign * (w / 2 - 12.7), 12.7, BORE, "rail")
        hole("brace", w / 2 - A + sign * layout.brace_bolt_x, 12.7, BORE, "pan")
        hole("endstop", 38.1 + sign * 25.4, 12.7, BORE, "pan")
        hole("sill", 25.4 + sign * 12.7, 12.7, BORE, "pan")
        for s in SIGNS:
            pan(sign * 106.7, s * 25.4 + layout.battery_y, BORE, "endstop")
            pan(sign * layout.brace_bolt_x, s * layout.brace, BORE, "brace")
            pan(sign * 12.7, layout.battery_y + s * layout.sill_y, BORE, "sill")
            slot(
                "pan",
                w / 2 - A + layout.strap_x * sign,
                d / 2 - A + layout.battery_y + layout.strap_y * s,
                34,
                6.4,
                "strap",
            )
            pan(PDH[0] + sign * 50.8, PDH[1] + s * 107.95, 4.6, "PDH")
            pan(SC[0] + sign * 32, SC[1] + s * 64, 4.6, "Systemcore")
    for name, width, height, pos in [("bridge", 240, 98, RADIO), ("switchplate", 134, 91, SWITCH)]:
        job(name, width, height, T, 1, "AL36")
        for sign in SIGNS:
            for s in SIGNS:
                x, y = sign * (width / 2 - 10), s * (height / 2 - 10)
                hole(name, width / 2 + x, height / 2 + y, BORE, "post")
                pan(pos[0] + x, pos[1] + y, BORE, name + " post")
    hole("bridge", 197, 49, 22.5, "am-3583 stem")
    for sign in SIGNS:
        for s in SIGNS:
            slot("bridge", 87 + 38.5 * sign, 49 + s * 33, 10, 5, "radio tie")
        hole("switchplate", 67 + sign * 28.575, 45.5 + sign * 13.97, 6.8, "CB185")
    for name, length in [("back_x", w + 2 * BACK), ("back_y", d)]:
        job(name, length, BH, BACK, 2, "PLY19")
        for sign in SIGNS:
            hole(name, length / 2 + sign * 104, 127 - BZ, 8.0, "tee nut")
    if payload := p.get("payload"):
        from .payload import HOLE, SLOT, anchors, half_run, outline, straps

        l, b, t = outline(payload)
        job("cargo_deck", l, b, t, 1, "CARGO-6061")
        for x, y in anchors(payload):
            pan(x, y, HOLE, "cargo post")
            hole("cargo_deck", l / 2 + x, b / 2 + y, HOLE, "cargo post")
        for x in straps(payload):
            for sign in SIGNS:
                slot(
                    "cargo_deck", l / 2 + x, b / 2 + sign * half_run(payload), *SLOT, "cargo strap"
                )
    return jobs


def integrated(graph, p, *, measure=False):
    """Add actual through holes, mounted hardware and device envelopes to the frame graph."""
    f = graph["features"]
    parts = graph["parts"]
    occ = graph["occurrences"]
    jobs = drill_map(p)
    layout = equipment(p)
    w, d = p["width_mm"], p["depth_mm"]
    cx, cy = w / 2, d / 2
    # Keep every replicated volume in the independent mass check.
    grams = {}

    def volume(k, v, rho=2700):
        parts[k] = {"body": body[k], "density_kg_m3": rho}
        grams[k] = v * rho * 1e-6

    body = {}

    def add(op, **fields):
        key = "fit_" + str(len(f))
        f[key] = {"op": op, **fields}
        return key

    def box(x, y, z, l, b, h):
        return add("box", origin=[x, y, z], size=[l, b, h])

    def cyl(x, y, z, diam, h, side=False):
        return add(
            "cylinder_y" if side else "cylinder", origin=[x, y, z], height=h, radius=diam / 2
        )

    def cut(k, tool):
        body[k] = add("cut", stock=body[k], tool=tool)

    def fuse(k, new):
        body[k] = add("fuse", left=body[k], right=new)

    def put(k, name, x, y, z, rotation=None):
        occ[name] = {"part": k, "origin": [round(cx + x, 3), round(cy + y, 3), round(z, 3)]}
        if rotation:
            occ[name]["rotation"] = rotation

    def block(k, l, b, h, rho):
        body[k] = box(-l / 2, -b / 2, 0, l, b, h)
        volume(k, l * b * h, rho)

    for k, j in jobs.items():
        l, b, h = j["size"]
        v = l * b * h
        if k in ("cross", "side"):
            body[k] = parts[k]["body"]
            v = 0  # Count only new cuts on the original drilled rails.
        else:
            body[k] = box(0, 0, 0, l, b, h)
        if k in ("brace", "sill", "endstop"):
            cut(k, box(-1, T, T, l + 2, W - 2 * T, W - 2 * T))
            v -= l * (W - 2 * T) ** 2
        if k == "pan":
            u = NOTCH - A
            for x in [0, l - u]:
                for y in [0, b - u]:
                    cut(k, box(x, y, -1, u, u, h + 2))
                    cut(k, cyl(x or u, y or u, -1, 2 * A, h + 2))
                    v -= h * (u * u + 0.75 * pi * A * A)
            if p.get("module") == "x2i" and not p.get("unrelieved_pan"):
                # X2i's fixed X60 bodies descend into the pan plane. Keep the
                # existing rail holes and add two local motor pockets per corner.
                near = 44 - A
                span = 120 - 44
                extension = 215 - NOTCH
                for long, cross, turned in [(l, b, False), (b, l, True)]:
                    for along in (u, long - u - extension):
                        for across in (near, cross - near - span):
                            x, y = (across, along) if turned else (along, across)
                            dx, dy = (span, extension) if turned else (extension, span)
                            cut(k, box(x, y, -1, dx, dy, h + 2))
                            v -= h * dx * dy
        for x, y, diam, role, face in j["holes"]:
            if role == "X2":
                continue
            tool = (
                cyl(x, -1, y, diam, b + 2, True)
                if face == "outside"
                else cyl(x, y, -1, diam, h + 2)
            )
            cut(k, tool)
            v -= pi * (diam / 2) ** 2 * j["depth"]
            if k.startswith("back_"):
                cut(k, cyl(x, y, h - 1.5, 18.6, 2.5))
                v -= pi / 4 * (18.6**2 - diam**2) * 1.5
        for x, y, length, width, _ in j["slots"]:
            run = length - width
            cut(k, box(x - run / 2, y - width / 2, -1, run, width, h + 2))
            for sign in SIGNS:
                cut(k, cyl(x + sign * run / 2, y, -1, width, h + 2))
            v -= h * (run * width + pi * (width / 2) ** 2)
        volume(k, v, 670 if k.startswith("back") else 2700)
    put("pan", "belly", -cx + A, -cy + A, PAN)
    for i, s in enumerate(SIGNS):
        put("brace", f"brace_{i}", -cx + A, s * layout.brace - 12.7, PAN - W)
        put("sill", f"sill_{i}", -25.4, layout.battery_y + s * layout.sill_y - 12.7, Z)
        put("endstop", f"end_{i}", s * 106.7 + 12.7, layout.battery_y - 38.1, Z, ROTATIONS[1])

    # A shank and head are one part. The nut or tapped post has a smooth bore.
    def screw(k, diam, length, head=9.5, height=2.6):
        body[k] = cyl(0, 0, -length, diam, length)
        fuse(k, cyl(0, 0, 0, head, height))
        volume(k, pi / 4 * (length * diam**2 + head**2 * height), 7850)

    def ring(k, od, id_, length, rho=7850):
        body[k] = cyl(0, 0, 0, od, length)
        cut(k, cyl(0, 0, -1, id_, length + 2))
        volume(k, pi / 4 * (od**2 - id_**2) * length, rho)

    screw("inch25", 4.826, 63.5)
    screw("inch35", 4.826, 88.9)
    screw("inch15", 4.826, 38.1)
    screw("inch05", 4.826, 12.7)
    ring("nut10", 9.4, 5, 5.8)

    def clamp(name, k, x, y, top, bot, nut="nut10", nut_h=5.8):
        put(k, name + "_bolt", x, y, top)
        put(nut, name + "_nut", x, y, bot - nut_h)

    for i, sign in enumerate(SIGNS):
        for j, x in enumerate(mounts(p)["cross"]):
            clamp(f"pan_c{i}_{j}", "inch25", x, sign * (cy - 12.7), Z + H, PAN)
        for j, y in enumerate(mounts(p)["side"]):
            deep = abs(y) == layout.brace
            clamp(
                f"pan_s{i}_{j}",
                "inch35" if deep else "inch25",
                sign * (cx - 12.7),
                y,
                Z + H,
                PAN - (W if deep else 0),
            )
        for j, s in enumerate(SIGNS):
            clamp(f"stop_e{i}_{j}", "inch15", sign * 106.7, s * 25.4 + layout.battery_y, Z + W, PAN)
            clamp(
                f"pan_b{i}_{j}", "inch15", sign * layout.brace_bolt_x, s * layout.brace, Z, PAN - W
            )
            clamp(
                f"stop_s{i}_{j}",
                "inch15",
                sign * 12.7,
                layout.battery_y + s * layout.sill_y,
                Z + W,
                PAN,
            )

    # Measured envelopes with functional mounting bores. Keep PDH ears and breaker
    # tabs low so mounting screws can seat and align with the mating part.
    def device(k, l, b, h, thickness, center_z, positions, diam, kg, inner):
        body[k] = box(-l / 2, -b / 2, 0, l, b, thickness)
        v = l * b * thickness
        if h > thickness:
            il, ib = inner
            fuse(k, box(-il / 2, -ib / 2, thickness, il, ib, h - thickness))
            v += il * ib * (h - thickness)
        for x, y in positions:
            cut(k, cyl(x, y, -1, diam, h + 2))
            v -= pi / 4 * diam**2 * thickness
        volume(k, v, round(kg * 1e9 / v, 3))
        put(k, k, *center_z)

    four = lambda x, y: [(i * x, j * y) for i in SIGNS for j in SIGNS]
    device("pdh", 111.2, 227.2, 39.7, 5.0, (*PDH, Z), four(50.8, 107.95), 5, 0.50, (110, 191))
    device("systemcore", 71.5, 135.5, 28.624, 23.184, (*SC, Z), four(32, 64), 4.5, 0.26, (58, 113))
    screw("m4short", 4, 16, 7.6, 2.2)
    screw("m4long", 4, 35, 7.6, 2.2)
    ring("nut4", 8, 4.2, 5)
    for i, (x, y) in enumerate(four(50.8, 107.95)):
        clamp("hub_" + str(i), "m4short", x + PDH[0], y, Z + 5, PAN, "nut4", 5)
    for i, (x, y) in enumerate(four(32, 64)):
        clamp("core_" + str(i), "m4long", x + SC[0], y, Z + 23.184, PAN, "nut4", 5)

    # Two bolt-on decks. Bottom screws enter from below.
    invert = [[1, 0, 0], [0, -1, 0], [0, 0, -1]]
    for k, base, high in [
        ("bridge", RADIO, layout.radio_post),
        ("switchplate", SWITCH, layout.switch_post),
    ]:
        l, b, _ = jobs[k]["size"]
        x, y = base
        put(k, k, x - l / 2, y - b / 2, Z + high)
        ring("post_" + k, 10.8, 5, high, 2700)
        for i, (u, v) in enumerate(four(l / 2 - 10, b / 2 - 10)):
            put("post_" + k, k + "_leg_" + str(i), x + u, y + v, Z)
            put("inch05", k + "_top_" + str(i), x + u, y + v, Z + high + T)
            put("inch05", k + "_bottom_" + str(i), x + u, y + v, PAN, invert)
    z = Z + layout.switch_post + T
    device(
        "breaker",
        74,
        48.4,
        43,
        10.3,
        (*SWITCH, z),
        [(28.575, 13.97), (-28.575, -13.97)],
        6.8,
        0.112,
        (42, 48),
    )
    ring("nut6", 11, 6.2, 6)
    screw("m6", 6, 25, 11, 3)
    for i, s in enumerate(SIGNS):
        clamp(
            "switch_" + str(i), "m6", s * 28.575, SWITCH[1] + s * 13.97, z + 10.3, z - T, "nut6", 6
        )
    z = Z + layout.radio_post + T
    block("vh109", 115, 54, 30, 970)
    put("vh109", "radio", -33, RADIO[1], z)
    body["rsl"] = cyl(0, 0, -29, 22, 29)
    fuse("rsl", cyl(0, 0, 0, 57, 53))
    volume("rsl", pi / 4 * (29 * 22**2 + 53 * 57**2), 310)
    put("rsl", "lamp", 77, RADIO[1], z)
    ring("rsl_ring", 30, 22.2, 8, 1080)
    put("rsl_ring", "lamp_ring", 77, RADIO[1], z - T - 8)

    # Closed rectangular webbing path. Width along X, the lower return passes
    # below the sheet and the sides fit the slots. Buckles are not modeled.
    def loop(k, width, half, gauge, height, sheet=T):
        bottom = -sheet - gauge
        body[k] = box(
            -width / 2,
            -half - gauge / 2,
            bottom,
            width,
            2 * half + gauge,
            height + 2 * gauge + sheet,
        )
        cut(
            k,
            box(
                -width / 2 - 1,
                -half + gauge / 2,
                -sheet,
                width + 2,
                2 * half - gauge,
                height + sheet,
            ),
        )
        volume(
            k,
            width
            * (
                (2 * half + gauge) * (height + 2 * gauge + sheet)
                - (2 * half - gauge) * (height + sheet)
            ),
            1100,
        )

    loop("tie", 4.8, 33, 1.2, 30)
    loop(
        "strap",
        25.4,
        layout.strap_y,
        1.6,
        layout.battery_height,
        T + W if p.get("low_profile") else T,
    )
    for i, s in enumerate(SIGNS):
        put("tie", "radio_tie_" + str(i), -33 + 38.5 * s, RADIO[1], z)
        put("strap", "hold_" + str(i), s * layout.strap_x, layout.battery_y, Z)
    block(
        "battery",
        184,
        layout.battery_depth,
        layout.battery_height,
        round(5846e6 / (184 * 80 * 170), 3),
    )
    put("battery", "battery", 0, layout.battery_y, Z)

    if payload := p.get("payload"):
        from .payload import AXIAL_DEPTH, POST_DIAMETER, anchors, half_run, outline, straps

        l, b, t = outline(payload)
        height = payload["post_mm"]
        deck_z = Z + height
        put("cargo_deck", "cargo_deck", -l / 2, -b / 2, deck_z)
        body["cargo_post"] = cyl(0, 0, 0, POST_DIAMETER, height)
        cut("cargo_post", cyl(0, 0, -1, 5, AXIAL_DEPTH + 1))
        cut("cargo_post", cyl(0, 0, height - AXIAL_DEPTH, 5, AXIAL_DEPTH + 1))
        volume("cargo_post", pi / 4 * (POST_DIAMETER**2 * height - 2 * 5**2 * AXIAL_DEPTH))
        for i, (x, y) in enumerate(anchors(payload)):
            put("cargo_post", f"cargo_post_{i}", x, y, Z)
            put("inch05", f"cargo_top_{i}", x, y, deck_z + t)
            put("inch05", f"cargo_bottom_{i}", x, y, PAN, invert)
        cargo_l, cargo_b, cargo_h = (payload["width_mm"], payload["depth_mm"], payload["height_mm"])
        density = round(payload["mass_kg"] * 1e9 / (cargo_l * cargo_b * cargo_h), 4)
        block("cargo_reference", cargo_l, cargo_b, cargo_h, density)
        put("cargo_reference", "cargo_reference", 0, 0, deck_z + t)
        loop("cargo_strap", 25.4, half_run(payload), 1.6, cargo_h, t)
        for i, x in enumerate(straps(payload)):
            put("cargo_strap", f"cargo_strap_{i}", x, 0, deck_z + t)

    # Deck hardware is inside the perimeter. The two fore/aft bumpers cover
    # the corner pads. Backers are drilled flat then rotated into place.
    screw("quarter", 6.35, 44.45, 12, 4)
    ring("washer", 16, 6.6, 1.5)
    body["tee"] = cyl(0, 0, 0, 7.9, 15)
    fuse("tee", cyl(0, 0, 15, 18, 1.5))
    cut("tee", cyl(0, 0, -1, 6.5, 19))
    volume("tee", pi / 4 * ((7.9**2 - 6.5**2) * 15 + (18**2 - 6.5**2) * 1.5), 7850)
    for i in range(4):
        fore = i % 2 == 0
        reach = cy if fore else cx
        back = "back_x" if fore else "back_y"
        span = jobs[back]["size"][0]
        pad = "pad_x" if fore else "pad_y"
        if i < 2:
            block(pad, span + (2 * FOAM if fore else 0), FOAM, BH, 35.24)

        # local X along rail, Y inward, Z up
        def outer(k, label, u, v, z, transform=None, i=i):
            rot = ROTATIONS[i]
            x, y = [row[0] * u + row[1] * v for row in rot[:2]]
            if transform:
                rot = [
                    [
                        sum(a * b for a, b in zip(row, col, strict=True))
                        for col in zip(*transform, strict=True)
                    ]
                    for row in rot
                ]
            put(k, "bumper_" + str(i) + "_" + label, x, y, z, rot)

        normal = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
        toward = [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
        outer(back, "back", -span / 2, -reach, BZ, normal)
        outer(pad, "pad", 0, -reach - BACK - FOAM / 2, BZ)
        for j, s in enumerate(SIGNS):
            outer("tee", "tee_" + str(j), s * 104, -reach - BACK + 16.5, 127, normal)
            outer("washer", "washer_" + str(j), s * 104, -reach + W, 127, toward)
            outer("quarter", "bolt_" + str(j), s * 104, -reach + W + 1.5, 127, toward)
    if measure:
        return sum(grams.get(o["part"], 0) for o in occ.values())
    return graph


def added_mass(p):
    from .swerve import bare

    return integrated(bare(p), p, measure=True)


def timeline(plan):
    names = plan["placements"]

    def stage(text, t, dt, prefix, offset=125):
        keys = sorted(n for n in names if n.startswith(prefix))
        return (text, t, t + dt, [([[n] for n in keys], (0, 0, offset), min(dt / 2, 0.5), 0)])

    steps = [
        stage("Removable belly pan", 12.4, 1.4, ("belly", "brace_"), -180),
        stage("Tie through both rail walls", 13.8, 1, ("pan_",)),
        stage("Battery cradle", 14.8, 1.1, ("sill_", "end_", "stop_")),
        stage("Power hub and controller", 15.9, 1.45, ("pdh", "systemcore", "hub_", "core_")),
        stage("Raised electronics bridges", 17.35, 1.45, ("bridge", "switchplate")),
        stage(
            "Power disconnect, radio and light", 18.8, 1.5, ("breaker", "switch_", "radio", "lamp")
        ),
        stage("Restrain battery", 20.3, 1.6, ("battery", "hold_")),
    ]
    for i, (x, y) in enumerate([(0, -200), (200, 0), (0, 200), (-200, 0)]):
        ids = [n for n in names if n.startswith("bumper_" + str(i) + "_")]
        start = 22 + i * 0.94
        steps.append(
            ("Removable bumper " + str(i + 1), start, start + 0.9, [([ids], (x, y, 0), 0, 0)])
        )
    if "cargo_deck" in names:
        steps.extend(
            [
                stage("Payload posts and lower screws", 26, 1.3, ("cargo_post_", "cargo_bottom_")),
                stage("Cut deck and upper screws", 27.3, 1.5, ("cargo_deck", "cargo_top_")),
                stage("Seat the reference cargo", 28.8, 1.2, ("cargo_reference",)),
                stage("Fit the removable straps", 30, 1.2, ("cargo_strap_",)),
            ]
        )
    return steps

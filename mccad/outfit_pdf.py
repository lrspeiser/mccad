"""Fitted drive base shop drawings in local part coordinates."""

from itertools import pairwise

from reportlab.lib.colors import HexColor

from .outfit import BACK, BH, BZ, FOAM, NOTCH, PDH, RADIO, SC, SWITCH, A, equipment
from .swerve import BORE, W, axes
from .swerve_pdf import AMBER, INK, PALE, STEEL, TEAL, WHITE, drawing, fmt


def plot(root, p, buy, load, check, jobs, mass_budget):
    layout = equipment(p)
    module = p.get("module", "x2").upper()
    c, text, line, rect, dot, dim, section, note, start, end = drawing(
        root,
        f"Outpace / {module} fitted chassis",
        "LOW PROFILE / REVIEW ONLY" if p.get("low_profile") else "FITTED DRIVE BASE",
        "B",
        6,
    )
    w, d = p["width_mm"], p["depth_mm"]

    def lines(x, y, items, step=21):
        for i, item in enumerate(items):
            note(x, y - step * i, item)

    def label(x, y, txt):
        text(x, y - 4, txt, 11, WHITE, True, "mid")

    def view(k, x, y, s, face="top"):
        job = jobs[k]
        l, b, h = job["size"]
        if face == "outside":
            b = h
        rect(x, y, l * s, b * s, STEEL, INK)
        if k == "pan":
            u = (NOTCH - A) * s
            for a, dx in [(0, 1), (l * s, -1)]:
                for v, dy in [(0, 1), (b * s, -1)]:
                    X = x + a + dx * u
                    Y = y + v + dy * u
                    rect(min(X, x + a) - 0.65, min(Y, y + v) - 0.65, u + 1.3, u + 1.3, WHITE)
                    line(X, y + v, X, Y, INK)
                    line(x + a, Y, X, Y, INK)
                    dot(X, Y, A * s, WHITE, INK)
                    if module == "X2I":
                        for horizontal in [True, False]:
                            near, far = (44 - A) * s, (120 - A) * s
                            end_cut = (215 - A) * s
                            points = [(u, near), (end_cut, near), (end_cut, far), (u, far)]
                            if not horizontal:
                                points = [(y0, x0) for x0, y0 in points]
                            path = [(x + a + dx * x0, y + v + dy * y0) for x0, y0 in points]
                            line(*path[0], *path[-1], WHITE, 2)
                            for start_pt, end_pt in pairwise(path):
                                line(*start_pt, *end_pt, INK)
        for a, v, diam, role, f in job["holes"]:
            if f != face:
                continue
            if k.startswith("back_"):
                dot(x + s * a, y + s * v, 9.3 * s, WHITE, AMBER)
            dot(x + s * a, y + s * v, s * diam / 2, WHITE, TEAL)
        for a, v, lng, width, _ in job["slots"]:
            c.setStrokeColor(HexColor(AMBER))
            c.setFillColor(HexColor(WHITE))
            c.roundRect(
                x + s * (a - lng / 2),
                y + s * (v - width / 2),
                s * lng,
                s * width,
                s * width / 2,
                fill=1,
            )

    def coord(v):
        return "   ".join(fmt(i) for i in sorted(set(v)))

    def xs(k, face="top", role=None):
        return coord(
            a for a, _, _, r, f in jobs[k]["holes"] if face == f and (role is None or r == role)
        )

    start(
        1,
        "Layout and assembly",
        f"{fmt(w)} x {fmt(d)}    /    bare perimeter {fmt(check['perimeter_in'])} in",
    )
    s = min(502 / (w + 165.1), 502 / (d + 165.1))
    a, b = 322 - w * s / 2, 395 - d * s / 2
    for off, col in [(BACK + FOAM, "#AC3944"), (BACK, "#C38F63"), (0, INK), (-W, WHITE)]:
        rect(a - off * s, b - off * s, (w + 2 * off) * s, (d + 2 * off) * s, col)
    view("pan", a + A * s, b + A * s, s)
    for k, pose in axes(p).items():
        x, y, _ = pose["origin"]
        dot(a + x * s, b + y * s, 57 * s, INK, TEAL)
        label(a + x * s, b + y * s, k.upper())
    for (x, y), u, v, txt, col in [
        (PDH, 111.2, 227.2, "PDH", INK),
        (SC, 71.5, 135.5, "SC", TEAL),
        ((0, layout.battery_y), 184, layout.battery_depth, "12 V", INK),
        (SWITCH, 134, 91, "120 A", AMBER),
        (RADIO, 240, 98, "RADIO   /   RSL", TEAL),
    ]:
        rect(322 + s * (x - u / 2), 395 + s * (y - v / 2), u * s, v * s, col)
        label(322 + x * s, 395 + y * s, txt)
    text(322, 668, "FRONT    /    +Y", 12, TEAL, True, "mid")
    dim(a, 104, w * s, fmt(w))
    section(617, 672, "01    /    Square and match the four corners")
    lines(
        617,
        643,
        [
            "Cross rails run full width. Fit sides between them. Datum RL is",
            "the rear-left frame corner. +X right, +Y forward, Z=0 at the floor.",
            f"Mount {module} below, gusset above. Use ten kit screws per corner.",
            "Check diagonals within 0.5, projection 2.5-4 below module flange,",
            "all 40 threads and full steering travel. Verify clamp without crush.",
        ],
    )
    section(617, 512, "02    /    Removable center assembly")
    lines(
        617,
        483,
        [
            "Install braces under pan, cradle and equipment above. Fasten",
            "from below where required before closing the frame. Add webbing.",
            "Lift the pan under the rails. Use 10 standard and 4 long through bolts.",
            "Fit bumpers, test tool access and cable slack. Install battery last.",
            "Disconnect power and support pan before loosening any mount.",
        ],
    )
    section(617, 351, "03    /    Review limits")
    lines(
        617,
        322,
        [
            f"Rail at {fmt(load['point_load_n'])} N midspan     /     {load['sag_mm']:.3f} mm sag     /     {load['bend_mpa']:.2f} MPa bending",
            f"Module at {fmt(load['lateral_n'])} N lateral     /     {load['nominal_shank_shear_mpa']:.2f} MPa shank shear",
            f"Single-wall bearing {load['single_wall_bearing_mpa']:.2f} MPa. Check all missing-bolt cases in loads.json.",
            "Separate static screens. Impact, pullout, joint slip and service access",
            "require testing. Electronics and fasteners are simplified envelopes.",
        ],
    )
    text(
        617,
        208,
        f"Estimated {mass_budget['estimated_assembly_kg']:.2f} kg with battery and modules, before harness and covers.",
        13,
        TEAL,
        True,
    )
    rect(617, 115, 516, 78, PALE)
    text(637, 165, f"USD {buy['subtotal_usd']:,.2f}    /    priced lines only", 17, TEAL, True)
    note(
        637,
        138,
        f"{len(buy['unpriced'])} open lines in buy.csv. Check kit contents, stock and lead times.",
    )
    end("Supersedes Rev A drilling. Use the fitted make.csv and both rail faces.")

    l, b, t = jobs["pan"]["size"]
    s = min(490 / l, 490 / b)
    start(2, "Removable belly pan", f"PAN    /    1 required    /    6061-T6   {fmt(t)} sheet")
    view("pan", 90, 164, s)
    dim(90, 135, l * s, fmt(l))
    dim(65, 164, b * s, fmt(b), True)
    u = NOTCH - A
    dim(90, 164 + (b - u) * s + 22, u * s, fmt(u))
    dim(90 + u * s - 27, 164 + (b - u) * s, u * s, fmt(u), True)
    text(
        90,
        103,
        "(0, 0)    /    projected lower left of blank    /    top view    /    front up",
        12,
        TEAL,
        True,
    )
    section(615, 674, "Hole groups    /    all combinations of X and Y")
    for i, (label_, role) in enumerate(
        [
            ("Cross rails", "rail"),
            ("Side + brace", "rail and brace"),
            ("Brace", "brace"),
            ("Battery ends", "endstop"),
            ("Battery sides", "sill"),
            ("Hub", "PDH"),
            ("Controller", "Systemcore"),
            ("Radio posts", "bridge post"),
            ("Switch posts", "switchplate post"),
        ]
    ):
        pts = [(x, y, z) for x, y, z, r, _ in jobs["pan"]["holes"] if r == role]
        if role == "rail":
            pts = pts[:6]
        row = 636 - i * 37
        if i % 2 == 0:
            rect(610, row - 11, 525, 33, STEEL)
        text(617, row, label_, 12, INK, True)
        text(709, row, "D " + fmt(pts[0][2]), 12, TEAL, True)
        text(760, row, "X   " + coord(a for a, _, _ in pts), 12)
        text(964, row, "Y   " + coord(v for _, v, _ in pts), 12)
    pts = [(x, y) for x, y, z, r, _ in jobs["pan"]["holes"] if r == "rail"][6:]
    text(617, 303, "Side alone", 12, INK, True)
    text(709, 303, "D " + fmt(BORE), 12, TEAL, True)
    text(760, 303, "X   " + coord(x for x, _ in pts), 12)
    text(964, 303, "Y   " + coord(y for _, y in pts), 12)
    slots = jobs["pan"]["slots"]
    section(615, 254, "Four through slots    /    34 x 6.4 overall    /    R3.2")
    lines(
        615,
        227,
        [
            "Centers X   "
            + coord(r[0] for r in slots)
            + "       Y   "
            + coord(r[1] for r in slots),
            "Cut along X. Round over and guard all webbing contact edges.",
            "All four corners have equal square removals. Add a circular R6.35",
            "relief centered at each inside corner. Finish bores before contour.",
            "X2i motor pockets per pan.dxf, two per corner."
            if module == "X2I"
            else "Test controller and hub patterns on a scrap coupon first.",
        ],
    )
    end("42 bores and 4 slots. Nominal tool geometry in pan.dxf. Apply cutter compensation in CAM.")

    start(3, "Rails and module gussets", "2 CROSS    /    2 SIDE    /    4 GUSSET")
    for k, y in [("cross", 653), ("side", 454)]:
        lng = jobs[k]["size"][0]
        section(
            54,
            y + 22,
            f"{k.upper()}    /    {fmt(lng)} long    /    25.4 x 50.8    /    {fmt(p['wall_mm'])} wall",
        )
        sc = 675 / lng
        view(k, 54, y - 23, sc)
        view(k, 54, y - 98, sc, "outside")
        text(54, y - 125, "X2    /    X   " + xs(k, role="X2"), 12, INK, True)
        lines(
            766,
            y + 2,
            [
                "TOP    /    D5.30 through both walls at Y12.7",
                "Pan X    " + xs(k, role="pan"),
                "",
                "OUTSIDE    /    D7 through both walls",
                "Bumper X    " + xs(k, "outside") + "     Z25.4",
            ],
        )
    line(54, 302, 1135, 302)
    a, b, s = 58, 97, 1.45
    path = c.beginPath()
    path.moveTo(a, b)
    for x, y in [(127, 0), (127, W), (38.1, W)]:
        path.lineTo(a + x * s, b + y * s)
    path.curveTo(a + 31.086 * s, b + W * s, a + W * s, b + 31.086 * s, a + W * s, b + 38.1 * s)
    path.lineTo(a + W * s, b + 127 * s)
    path.lineTo(a, b + 127 * s)
    path.close()
    c.setFillColor(HexColor(STEEL))
    c.setStrokeColor(HexColor(INK))
    c.drawPath(path, fill=1)
    for x, y, z, _, _ in jobs["gusset"]["holes"]:
        dot(a + x * s, b + y * s, z * s / 2)
    section(282, 260, "GUSSET   /   127 square blank   /   3.175 sheet")
    lines(
        282,
        234,
        [
            "Both legs 25.4 wide. Inside R12.7 at (38.1, 38.1).",
            "D5.30 through, 5 on each arm, centerline 12.7.",
            "Stations from outer heel, both directions",
            "63.5     76.2     88.9     101.6     114.3",
            "Use gusset.dxf profile including inside radius.",
        ],
    )
    section(766, 260, "Drill fixture    /    proposed inspection")
    lines(
        766,
        234,
        [
            "Face drawings share left datum. Rotate about X.",
            "Top Y=0 at outside edge. Outside Z=0 at bottom.",
            "Saw lengths +/-0.10. Finish D5.30 +0.10 / -0.",
            "Check radial stack error <=0.15 at each X2 tap.",
            "Deburr. Confirm actual tool and screw fit.",
        ],
    )
    end("Tube outlines on REFERENCE_ONLY. Use each pattern once per part. No turning operations.")
    # Mounts
    start(4, "Battery cradle and control decks", "All views from above    /    lower left origin")
    for k, x, y, scale in [
        ("brace", 55, 622, 638 / l),
        ("endstop", 55, 487, 2),
        ("sill", 340, 487, 2),
    ]:
        lng = jobs[k]["size"][0]
        section(x, y + scale * 25.4 + 15, f"{k.upper()}    /    2 x {fmt(lng)} long")
        view(k, x, y, scale)
        note(x, y - 23, "X   " + xs(k))
    section(736, 671, "1 x 1 x 1/8 in tube    /    D5.30 at Y12.7")
    lines(
        736,
        644,
        [
            "Drill both walls. Use 12 x 1.5 in #10-32 + locknuts",
            "for stops and inboard brace points. At the rails use",
            "4 x 3.5 in through braces, 10 x 2.5 in elsewhere.",
            "Side position provisional. Verify retention and terminals."
            if p.get("low_profile")
            else "Shim battery to stops and loop two 1 in straps.",
            f"Braces +/-{fmt(layout.brace)} Y. Battery Y {fmt(layout.battery_y)}. Loop under braces."
            if p.get("low_profile")
            else f"Brace rows at +/-{fmt(layout.brace)} Y from center. Strap gap {min(c['final_distance_mm'] for c in check['strap_checks']):.1f}.",
            f"Battery-only 3g screen per brace at {check['brace_load_n']:.1f} N",
            f"{check['brace_mpa']:.2f} MPa bending   /   {check['brace_sag_mm']:.3f} mm sag",
        ],
    )
    line(54, 430, 1135, 430)
    section(54, 396, "BRIDGE    /    240 x 98 x 3.175    /    1")
    section(653, 396, "SWITCHPLATE    /    134 x 91 x 3.175    /    1")
    view("bridge", 55, 209, 1.72)
    view("switchplate", 655, 209, 1.85)
    lines(
        55,
        181,
        [
            "4 x D5.30 at (10, 10) and symmetric. D22.5 signal stem at (197, 49).",
            "4 slots along X, 10 x 5 overall. Centers X48.5 and 125.5, Y16 and 82.",
            f"Tie radio with LEDs visible. Use four {fmt(layout.radio_post)} tapped posts.",
        ],
    )
    lines(
        655,
        181,
        [
            f"4 x D5.30 at (10, 10) and symmetric. Use four {fmt(layout.switch_post)} posts.",
            "2 x D6.8 at (38.425, 31.53) and (95.575, 59.47).",
            "Verify actual CB185 pattern and disconnect access before cutting.",
        ],
    )
    end(
        "Tap depth and clearance to suit #10-32 x 0.5 in screws into both ends of each purchased post."
    )

    start(5, "Removable bumper segments", "Outboard faces    /    Z measured up from floor")
    for k, y in [("back_x", 559), ("back_y", 342)]:
        lng = jobs[k]["size"][0]
        section(
            55, y + 116, f"{k.upper()}    /    2 x {fmt(lng)} x {fmt(BH)} x {fmt(BACK)} plywood"
        )
        view(k, 55, y, 570 / lng)
        dim(55, y - 26, 570, fmt(lng))
        lines(
            667,
            y + 83,
            [
                ("FRONT AND REAR" if k == "back_x" else "LEFT AND RIGHT")
                + "    /    bottom left datum",
                f"2 x D8 through at X   {xs(k)}     Y{fmt(127 - BZ)}",
                "Outboard D18.6 x 1.5 deep concentric recess for tee nut.",
                f"Foam    /    2 x {fmt(jobs['pad' + k[-2:]]['size'][0])} long x {fmt(BH)} tall x {fmt(FOAM)} deep",
            ],
        )
    line(55, 290, 1135, 290)
    section(307, 262, "Section    /    nominal unloaded height")
    x, y = 82, 104
    for a, dim_, color in [(0, FOAM, "#AC3944"), (FOAM, BACK, "#C38F63")]:
        rect(x + a * 1.3, y + BZ, dim_ * 1.3, BH, color)
    rect(x + (FOAM + BACK) * 1.3, y + 101.6, 33, 50.8, STEEL, INK)
    for z in [63.5, 146.05]:
        line(65, y + z, 230, y + z, TEAL, 1.5)
        text(239, y + z - 5, fmt(z), 11, TEAL, True)
    line(65, y, 230, y)
    text(239, y - 4, "0", 11)
    lines(
        307,
        228,
        [
            f"Bottom {fmt(BZ)}. Top {fmt(BZ + BH)}.",
            "2026 height reference in teal.",
            f"Margin {fmt(check['zone_margin_mm'])} above and below.",
            "2.2 lb/ft3 closed-cell PE.",
            f"Overall before wraps {fmt(w + 165.1)} x {fmt(d + 165.1)}.",
        ],
    )
    section(667, 262, "Fit before wrapping")
    lines(
        667,
        236,
        [
            "From inside, 1/4-20 x 1.75 in bolt, 1.5 washer, rail and tee nut.",
            "Check engagement, flush heads, retention and repeated removal.",
            "Long pads cover the corners. Fit cloth to actual seam thickness.",
            "Cover all exposed foam. Make red and blue sets with team digits.",
            "Verify both colors, rigid attachment and final height on hardware.",
            "Review new season rules and test impacts before field use.",
        ],
    )
    end(
        "Check stock thickness and tee nut flange before boring. Cover and markings excluded from CAD."
    )

    start(
        6,
        "Power and network plan",
        "Planning only    /    confirm production Systemcore and season rules",
    )

    def node(x, y, t, col=INK):
        rect(x, y, 165, 48, col)
        label(x + 82.5, y + 24, t)

    for x, t in [(54, "12 V BATTERY"), (330, "KEYED SB"), (606, "120 A BREAKER"), (882, "REV PDH")]:
        node(x, 606, t)
    for x in [219, 495, 771]:
        line(x, 630, x + 111, 630, AMBER, 2.5)
        text(x + 55, 645, "+  6 AWG", 11, AMBER, True, "mid")
    line(137, 606, 137, 569, INK, 2)
    line(137, 569, 412, 569, INK, 2)
    line(412, 569, 412, 606, INK, 2)
    line(437, 606, 437, 569, INK, 2)
    line(437, 569, 964, 569, INK, 2)
    line(964, 569, 964, 606, INK, 2)
    text(673, 579, "6 AWG negative return via SB", 11, INK, True, "mid")
    section(54, 520, "PDH branches    /    separate supply and return pairs")
    for i, items in enumerate(
        [
            [
                "00 - 07",
                "8 x Kraken X60",
                "40 A each",
                "10 AWG",
                "RR, FR, FL, RL. Drive then steer at each corner.",
            ],
            [
                "20",
                "Systemcore",
                "10 A provisional",
                "Kit PWR lead",
                "Confirm actual power adapter and required protection.",
            ],
            [
                "21",
                "VH-109 v1.5",
                "10 A",
                "18 AWG",
                "Dedicated direct 12 V. Verify client mode and revision.",
            ],
            [
                "22",
                "4 x CANcoder",
                "5 A",
                "18 AWG",
                "Insulated fan-out. Retain approved device pigtails.",
            ],
        ]
    ):
        if i % 2 == 0:
            rect(54, 466 - i * 38, 1081, 38, STEEL)
        for x, t_ in zip([65, 165, 377, 538, 684], items, strict=True):
            text(x, 479 - i * 38, t_, 13, INK, x == 65)
    section(54, 318, "CAN0    /    proposed IDs in physical chain order")
    for i, name in enumerate(
        ["SC", "RR   01 - 03", "FR   04 - 06", "FL   07 - 09", "RL   10 - 12", "PDH   20"]
    ):
        if i:
            line(54 + i * 183 - 18, 271, 54 + i * 183, 271, TEAL, 2)
        node(54 + i * 183, 247, name, TEAL)
    lines(
        54,
        219,
        [
            "Order within each corner is drive, steer, azimuth. Use twisted CAN pair. Verify termination only at both ends and measure with power off.",
            "Use Cat5e from Systemcore to the v1.5 RIO port and the supplied RSL adapter to the lamp. Confirm delivered pinouts and status indication.",
            "Use wiring.csv to plan lengths. Route, strain-relieve and measure on the chassis before cutting. Isolate terminals and protect sharp edges.",
            "Check conductor sizes, fuses, polarity, chassis isolation, disconnect access and port clearance with a qualified lead before connecting power.",
        ],
    )
    end(
        "See electrical.json, wiring.csv, can.csv and bringup.csv. Leave offsets unset until measured."
    )
    c.save()

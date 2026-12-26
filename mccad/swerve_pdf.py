"""Dimensioned A3 shop packet. Nominal mm, never use the PDF as a scale template."""

from math import hypot

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen.canvas import Canvas

from .swerve import BORE, ELBOW, HOLES, INCH, OFFSET, PLATE, H, L, R, W, axes, blanks
from .swerve_stock import DOCS, DRAWING

INK = "#102D43"
TEAL = "#006C70"
PALE = "#E5F3F1"
STEEL = "#E6EDF4"
AMBER = "#994914"
MUTED = "#496474"
WHITE = "#FFFFFF"


def fmt(n):
    return (f"{n:.3f}").rstrip("0").rstrip(".")


def drawing(root, title, product, revision, count):
    c = Canvas(str(root / "shop.pdf"), pagesize=landscape(A3), invariant=1)
    c.setTitle(title)

    def text(x, y, s, size=14, color=INK, bold=False, anchor="left"):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.setFillColor(HexColor(color))
        {"left": c.drawString, "mid": c.drawCentredString, "right": c.drawRightString}[anchor](
            x, y, str(s)
        )

    def line(x, y, u, v, color=MUTED, weight=1):
        c.setStrokeColor(HexColor(color))
        c.setLineWidth(weight)
        c.line(x, y, u, v)

    def rect(x, y, w, h, fill=STEEL, border=None):
        c.setFillColor(HexColor(fill))
        c.setLineWidth(1)
        if border:
            c.setStrokeColor(HexColor(border))
        c.rect(x, y, w, h, fill=1, stroke=bool(border))

    def dot(x, y, r, fill=WHITE, border=TEAL):
        c.setFillColor(HexColor(fill))
        c.setStrokeColor(HexColor(border))
        c.setLineWidth(1)
        c.circle(x, y, r, stroke=1, fill=1)

    def dim(x, y, d, s, vertical=False):
        c.saveState()
        c.translate(x, y)
        if vertical:
            c.rotate(90)
        line(0, 0, d, 0, TEAL)
        for a in (0, d):
            line(a, -5, a, 5, TEAL)
            line(a - 3, -3, a + 3, 3, TEAL)
        text(d / 2, 6, s, 13, TEAL, True, "mid")
        c.restoreState()

    def section(x, y, s):
        text(x, y, s, 15, TEAL, True)

    def note(x, y, s):
        text(x, y, s, 13, MUTED)

    def start(n, title, ref):
        rect(0, 822, 1191, 20, TEAL)
        text(54, 784, "Outpace    /    WCP X2     +     " + product, 14, TEAL, True)
        text(54, 735, title, 32, INK, True)
        text(
            1134,
            784,
            f"REVIEW    /    REV {revision}    /    {n:02d}  OF  {count:02d}",
            14,
            AMBER,
            True,
            "right",
        )
        text(1134, 739, ref, 15, MUTED, True, "right")
        line(54, 710, 1135, 710)

    def end(msg):
        line(54, 72, 1135, 72)
        text(54, 43, msg, 13, INK, True)
        text(
            1135,
            43,
            "MILLIMETRES    /    DO NOT SCALE    /    FIRST ARTICLE REQUIRED",
            12,
            AMBER,
            True,
            "right",
        )
        c.showPage()

    return c, text, line, rect, dot, dim, section, note, start, end


def plot(root, p, buy, load):
    c, text, line, rect, dot, dim, section, note, start, end = drawing(
        root, "Outpace / WCP X2 - mechanical shop packet", "MECHANICAL DRIVE BASE", "A", 4
    )
    w, d = p["width_mm"], p["depth_mm"]
    start(
        1,
        "Assembly and datums",
        f"{fmt(w / INCH)} x {fmt(d / INCH)} in before bumpers    /    Standard tube mount",
    )
    s = min(474 / w, 455 / d)
    a, b = 117, 147
    for y in [0, d - W]:
        rect(a, b + y * s, w * s, W * s, STEEL, INK)
    for x in [0, w - W]:
        rect(a + x * s, b + W * s, W * s, (d - 2 * W) * s, PALE, TEAL)
    for k, v in axes(p).items():
        x, y, _ = v["origin"]
        u, v = a + x * s, b + y * s
        dot(u, v, 60 * s, PALE, TEAL)
        line(u - 11, v, u + 11, v, TEAL)
        line(u, v - 11, u, v + 11, TEAL)
        text(u, v + 17, k.upper(), 13, TEAL, True, "mid")
        for i, j in HOLES:
            dot(
                a + (i if x < w / 2 else w - i) * s,
                b + (j if y < d / 2 else d - j) * s,
                1.9,
                INK,
                INK,
            )
    dim(a, b - 26, w * s, fmt(w))
    dim(a - 27, b, d * s, fmt(d), True)
    dim(a + s * OFFSET, b + d * s + 19, (w - 2 * OFFSET) * s, fmt(w - 2 * OFFSET) + " AXES")
    dim(a + w * s + 25, b + s * OFFSET, (d - 2 * OFFSET) * s, fmt(d - 2 * OFFSET) + " AXES", True)
    x = a + w * s / 2
    y = b + d * s / 2
    text(x, y + 10, "+Y   /   FRONT", 15, TEAL, True, "mid")
    line(x, y + 35, x, y + 64, TEAL, 2)
    for sign in (-1, 1):
        line(x, y + 64, x + sign * 6, y + 55, TEAL, 2)
    text(x, y - 22, "Top view  /  steering centers", 13, MUTED, False, "mid")
    text(x, y - 42, "88.90 from both outside edges", 13, MUTED, False, "mid")
    text(
        a,
        88,
        "Origin at rear left outside corner. +X points right. Circles mark axes only.",
        12,
        MUTED,
    )
    section(677, 671, "01    /    Frame fit-up")
    note(677, 643, "Cross rails run full width at the front and rear.")
    note(677, 622, "Side rails butt between them. Clamp on a flat fixture.")
    note(677, 601, f"Outside diagonals {hypot(w, d):.2f} nominal. Match within 0.50.")
    note(677, 580, "Keep all tube holes vertical. Deburr the hidden exits.")
    section(677, 535, "02    /    One mounting screw in section")
    # Magnified nominal cross section through one bolt, top down.
    x, y, s = 754, 217, 4.2
    for z, h, fill in [(0, 2 * PLATE, TEAL), (2 * PLATE, H, STEEL), (2 * PLATE + H, PLATE, PALE)]:
        rect(x - 12.7 * s, y + z * s, W * s, h * s, fill, INK)
    t = p["wall_mm"]
    rect(x - (12.7 - t) * s, y + (2 * PLATE + t) * s, (W - 2 * t) * s, (H - 2 * t) * s, WHITE, INK)
    top = y + (3 * PLATE + H) * s
    rect(x - 5 * s, top, 10 * s, 2.6 * s, AMBER)
    rect(x - 2.413 * s, top - 63.5 * s, 4.826 * s, 63.5 * s, AMBER)
    for v, label in [
        (top + 6, "#10-32 x 2.50 in BHCS   /   WCP-0261"),
        (top - 9, "3.175 gusset above rail"),
        (y + 143, "50.80 tube height, 25.40 wide"),
        (y + 14, "6.35 tapped flange below rail"),
        (y - 11, "3.175 nominal tip projection"),
    ]:
        line(x + 12, v, x + 80, v)
        text(x + 89, v - 4, label, 12, INK, True)
    note(677, 153, "Install 10 screws per corner. Hand-start all before tightening.")
    note(677, 132, "Check clamp, thread fit, steering and tool access on real stock.")
    note(677, 111, "Use supplier assembly instructions. No torque is specified here.")
    end("A01    /    Hole datums on sheets 02 and 03. See drive.json for robot coordinates.")
    start(2, "Tube cut and drill schedule", "6061-T6    /    " + p["tube"] + "    /    Plain stock")
    for n, (name, (length, holes)) in enumerate(blanks(p).items()):
        y = 607 - n * 226
        text(54, y + 59, ["A   /   Cross rails", "B   /   Side rails"][n], 21, INK, True)
        text(
            324,
            y + 60,
            f"2 REQUIRED     /     {fmt(length / INCH)} in     /     {name}.dxf",
            15,
            TEAL,
            True,
        )
        sc = 1010 / length
        x = 89
        rect(x, y - 10, 1010, W * sc, STEEL, INK)
        line(x, y - 10 + 12.7 * sc, x + 1010, y - 10 + 12.7 * sc, MUTED, 0.5)
        for i, (hx, hy) in enumerate(holes):
            dot(x + hx * sc, y - 10 + hy * sc, BORE / 2 * sc)
        dim(x, y - 35, 1010, fmt(length) + " +/-0.10")
        dim(x - 18, y - 10, W * sc, "25.4", True)
        text(
            54,
            y - 66,
            "X FROM FINISHED LEFT END    /    10 HOLES    /    ALL Y = 12.70 FROM LOWER LONG EDGE",
            12,
            TEAL,
            True,
        )
        for i, (hx, _) in enumerate(holes):
            u = 54 + i * 108
            rect(u, y - 105, 105, 29, STEEL)
            text(u + 52, y - 95, fmt(hx), 14, INK, True, "mid")
    line(54, 242, 1135, 242)
    section(54, 211, "03    /    Both narrow faces")
    for i, txt in enumerate(
        [
            "Saw square and finish to length before locating X0. Top view of the 25.40 face.",
            "Drill 10 positions through both walls. Use a jig or re-index to reach the second face.",
            "Hole diameter 5.30 +0.10/-0.00. Keep centers within 0.10 radial of nominal.",
            "REFERENCE_ONLY is the stock outline. Machine only DRILL_THRU on the tubes.",
        ]
    ):
        note(54, 183 - 23 * i, txt)
    s = 2.05
    rect(831, 115, W * s, H * s, STEEL, INK)
    rect(831 + t * s, 115 + t * s, (W - 2 * t) * s, (H - 2 * t) * s, WHITE, INK)
    dim(809, 115, H * s, "50.80", True)
    dim(831, 98, W * s, "25.40")
    text(911, 190, "END VIEW", 13, INK, True)
    note(911, 164, "Wall " + fmt(t) + " nominal")
    note(911, 142, "Confirm extrusion radii")
    note(911, 120, "and actual dimensions.")
    end("D02    /    CNC data at 1:1 in mm. See drill.csv for the complete hole table.")

    start(3, "Corner gusset", "4 REQUIRED    /    6061-T6    /    3.175 thick    /    gusset.dxf")
    a, b, s = 137, 160, 3.55
    path = c.beginPath()
    path.moveTo(a, b)
    for x, y in [(L, 0), (L, W), (ELBOW, W)]:
        path.lineTo(a + x * s, b + y * s)
    path.arcTo(
        a + W * s, b + W * s, a + (ELBOW + R) * s, b + (ELBOW + R) * s, startAng=270, extent=-90
    )
    for x, y in [(W, L), (0, L), (0, 0)]:
        path.lineTo(a + s * x, b + s * y)
    path.close()
    c.setFillColor(HexColor(PALE))
    c.setStrokeColor(HexColor(INK))
    c.drawPath(path, fill=1, stroke=1)
    for i, (x, y) in enumerate(HOLES):
        u, v = a + x * s, b + y * s
        dot(u, v, BORE * s / 2)
        line(u - 5, v, u + 5, v)
        line(u, v - 5, u, v + 5)
        text(u if i < 5 else u + 26, v + 19 if i < 5 else v - 4, i + 1, 12, TEAL, True, "mid")
    dim(a, b - 29, L * s, "127.00")
    dim(a - 29, b, L * s, "127.00", True)
    dim(a, b + L * s + 20, W * s, "25.40")
    dim(a + L * s + 24, b, W * s, "25.40", True)
    line(a + 29.12 * s, b + 29.12 * s, a + 57 * s, b + 57 * s, TEAL)
    text(a + 57 * s + 5, b + 57 * s + 4, "R12.70", 15, TEAL, True)
    note(a + 57 * s + 5, b + 57 * s - 17, "Center (38.10, 38.10)")
    text(a, 90, "X0 Y0 at outside square corner. +X right, +Y up. Top face shown.", 12, MUTED)
    section(691, 661, "04    /    Through holes")
    for i, label in enumerate(["ID", "X", "Y", "DIAMETER"]):
        text(711 + 105 * i, 620, label, 12, MUTED, True)
    for i, (x, y) in enumerate(HOLES):
        u = 585 - 28 * i
        if i % 2 == 0:
            rect(691, u - 8, 430, 27, STEEL)
        for j, v in enumerate([str(i + 1), f"{x:.2f}", f"{y:.2f}", "5.30"]):
            text(711 + j * 105, u, v, 13, INK, True)
    section(691, 285, "05    /    Router process")
    for i, txt in enumerate(
        [
            "Face up on supported stock. Locate and bore first.",
            "Use CUT_OUTSIDE for the final closed contour.",
            "Include the tangent inside arc. Retain work for the last cut.",
            "Holes 5.30 +0.10/-0.00. Center error 0.10 radial maximum.",
            "Profile +/-0.15. Deburr both faces and break sharp edges.",
            "Confirm the finished part seats flat on both tubes.",
        ]
    ):
        note(691, 254 - i * 24, txt)
    end("D03    /    One pattern fits all four corners. Rotate by quarter turns.")
    start(
        4,
        "Purchasing and inspection",
        "REFERENCE USD    /    12 DEC 2026    /    CHECK STOCK AND REVISION",
    )
    for x, txt in [
        (63, "WCP SKU"),
        (214, "DESCRIPTION"),
        (662, "QTY"),
        (747, "UNIT"),
        (859, "EXTENDED"),
        (1003, "SUPPLIER"),
    ]:
        text(x, 665, txt, 12, TEAL, True)
    for i, row in enumerate(buy["items"]):
        y = 623 - 39 * i
        if i % 2 == 0:
            rect(54, y - 12, 1080, 38, STEEL)
        text(63, y, row["sku"], 14, INK, True)
        text(214, y, row["item"])
        text(662, y, row["quantity"])
        text(747, y, f"${row['unit_usd']:,.2f}")
        text(859, y, f"${row['extended_usd']:,.2f}")
        text(1003, y, "Open catalog", 13, TEAL, True)
        c.linkURL(row["order_url"], (1000, y - 5, 1123, y + 15), relative=0)
    rect(54, 360, 1080, 44, INK)
    text(
        63,
        375,
        "MECHANICAL PARTS AND FULL STOCK    /    NO TAX, FREIGHT, MACHINING OR CONTROL SYSTEM",
        12,
        WHITE,
        True,
    )
    text(1115, 374, f"${buy['subtotal_usd']:,.2f}", 18, WHITE, True, "right")
    section(54, 317, "06    /    Kit contents")
    section(614, 317, "07    /    First article and release limits")
    for i, txt in enumerate(
        [
            "KIT-0093 includes the molded wheel, tread, motor spacers,",
            "encoder mount, magnet and ten WCP-0261 mounting screws.",
            "Use a 12T drive pinion, 10T steering pinion and 18T second stage.",
            "Buy one 47 in stick per rail. One 12 x 12 in offcut can replace",
            "the full sheet if material, thickness and workholding are confirmed.",
            "No custom lathe operations. Supply machine-specific CAM locally.",
        ]
    ):
        note(54, 286 - 23 * i, txt)
    for i, txt in enumerate(
        [
            "Check both diagonals and the hole stack against one real module.",
            "Proposed maximum offset to tapped axis through stack is 0.15 mm.",
            "Measure tip projection (2.5 to 4.0 mm). Verify free steering and cables.",
            f"Rail screen at {load['point_load_n']:g} N midspan gives {load['sag_mm']:.3f} mm sag.",
            "This is a separate static estimate. Check impacts, preload, tube crush,",
            "fastener retention, fatigue and actual operating loads before use.",
        ]
    ):
        note(614, 286 - 23 * i, txt)
    for x, label, url in [
        (54, "WCP module drawing", DRAWING),
        (300, "WCP mounting guidance", DOCS + "applications/tube-mounting"),
    ]:
        text(x, 110, label, 13, TEAL, True)
        c.linkURL(url, (x, 105, x + 200, 127), relative=0)
    note(614, 110, "See bringup.csv for the electronics and integration checklist.")
    end("B04    /    Stock orders are estimates. No orders have been placed.")
    c.save()

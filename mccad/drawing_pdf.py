"""Render model-backed review drawings and dimension tables as vector PDF."""

import math

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from .solids import extents

INK = HexColor("#152936")
MUTED = HexColor("#465d6b")
LINE = HexColor("#a3b1b9")
TEAL = HexColor("#076b72")
PALE = HexColor("#eff5f6")
AMBER = HexColor("#8f411c")
PAGE_W, PAGE_H = landscape(A3)
MARGIN = 42
RIGHT = PAGE_W - MARGIN


def fmt(value):
    return f"{0.0 if abs(value) < 0.00005 else value:.4f}".rstrip("0").rstrip(".")


def title_of(spec, info):
    label = spec["title"] or info["target"].replace("_", " ").replace("-", " ").title()
    return label


class SheetWriter:
    def __init__(self, destination, source, pages):
        self.c = Canvas(str(destination), pagesize=(PAGE_W, PAGE_H), invariant=1)
        self.c.setTitle("Outpace reviewed geometry")
        self.c.setAuthor("Outpace")
        self.source = source
        self.pages = pages
        self.page = 0

    def text(self, x, y, value, size=12, *, ink=INK, bold=False, at="left"):
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.setFillColor(ink)
        if at == "right":
            self.c.drawRightString(x, y, value)
        elif at == "center":
            self.c.drawCentredString(x, y, value)
        else:
            self.c.drawString(x, y, value)

    def line(self, x, y, u, v, ink=LINE, weight=0.65):
        self.c.setStrokeColor(ink)
        self.c.setLineWidth(weight)
        self.c.line(x, y, u, v)

    def header(self, name, subtitle):
        self.page += 1
        self.c.setFillColor(TEAL)
        self.c.rect(0, PAGE_H - 10, PAGE_W, 10, fill=1, stroke=0)
        self.text(MARGIN, PAGE_H - 43, "Outpace  /  ENGINEERING DRAWING", 12, ink=TEAL, bold=True)
        available = RIGHT - MARGIN - stringWidth(subtitle, "Helvetica", 12) - 35
        name_size = min(28, available / max(1, stringWidth(name, "Helvetica-Bold", 1)))
        self.text(MARGIN, PAGE_H - 88, name, name_size, bold=True)
        self.text(
            RIGHT,
            PAGE_H - 43,
            f"REVIEW  /  {self.page:02d} OF {self.pages:02d}",
            12,
            ink=AMBER,
            bold=True,
            at="right",
        )
        self.text(RIGHT, PAGE_H - 88, subtitle, 12, ink=MUTED, at="right")
        self.line(MARGIN, PAGE_H - 105, RIGHT, PAGE_H - 105)

    def footer(self, info):
        self.line(MARGIN, 61, RIGHT, 61)
        if self.source["kind"] == "native":
            identity = self.source["project"] + "   /   " + self.source["revision"][:16]
        else:
            identity = "Checked STEP   /   " + self.source["step_sha256"][:16]
        self.text(MARGIN, 40, f"{identity}   /   Sheet {info['sheet']:02d}", 10, ink=MUTED)
        self.text(
            RIGHT,
            40,
            "MILLIMETRES   /   DO NOT SCALE   /   DESIGN REVIEW",
            10,
            ink=AMBER,
            bold=True,
            at="right",
        )
        self.c.showPage()

    def path(self, paths, to_sheet, *, hidden=False):
        self.c.saveState()
        self.c.setStrokeColor(LINE if hidden else INK)
        self.c.setLineWidth(0.55 if hidden else 1.05)
        if hidden:
            self.c.setDash(3.6, 2.6)
        path = self.c.beginPath()
        for points in paths:
            path.moveTo(*to_sheet(*points[0]))
            for point in points[1:]:
                path.lineTo(*to_sheet(*point))
        self.c.drawPath(path)
        self.c.restoreState()

    def dimension(self, fixed, lo, hi, locator, caption, *, vertical=False):
        self.c.saveState()
        if vertical:
            self.c.translate(fixed, 0)
            self.c.rotate(90)
            fixed, locator = 0, fixed - locator
        self.line(lo, fixed, hi, fixed, TEAL)
        for position in (lo, hi):
            self.line(position, min(fixed, locator) - 4, position, max(fixed, locator) + 4, TEAL)
            self.line(position - 3, fixed - 3, position + 3, fixed + 3, TEAL)
        self.text((lo + hi) / 2, fixed + 6, caption, 11, ink=TEAL, bold=True, at="center")
        self.c.restoreState()

    def model(self, spec, info, views):
        self.header(
            title_of(spec, info), f"{info['frame'].upper()} FRAME  /  TOP, FRONT, RIGHT AND ISO"
        )
        model_boxes = {
            "top": (55, 408, 515, 302),
            "front": (55, 120, 515, 253),
            "right": (623, 120, 515, 253),
            "isometric": (623, 408, 515, 302),
        }

        def scale(name):
            _, _, width, height = model_boxes[name]
            x0, y0, x1, y1 = views[name]["bounds_mm"]
            return min((width - 105) / (x1 - x0), (height - 93) / (y1 - y0))

        common = min(scale(name) for name in ("top", "front", "right"))
        bounds = info["bounds_mm"]
        x_center = (bounds[0] + bounds[3]) / 2
        z_center = (bounds[2] + bounds[5]) / 2
        span = info["spans_mm"]
        ranges = {"top": ("x", "y"), "front": ("x", "z"), "right": ("y", "z")}

        for name, (x, y, w, h) in model_boxes.items():
            view = views[name]
            ax, ay, bx, by = view["bounds_mm"]
            s = scale(name) if name == "isometric" else common
            u = x_center if name in {"top", "front"} else (ax + bx) / 2
            v = z_center if name in {"front", "right"} else (ay + by) / 2

            def centre(a, b, x=x, y=y, w=w, h=h, s=s, u=u, v=v):
                return x + w / 2 + (a - u) * s, y + h / 2 + (b - v) * s

            label = name.upper()
            if name in ranges:
                label += "  /  +" + ", +".join(axis.upper() for axis in ranges[name])
            self.text(x, y + h - 8, label, 11, ink=TEAL, bold=True)
            self.path(view["hidden"], centre, hidden=True)
            self.path(view["visible"], centre)
            if name in ranges:
                axes = ranges[name]
                lower = tuple(bounds["xyz".index(a)] for a in axes)
                upper = tuple(bounds["xyz".index(a) + 3] for a in axes)
                left, bottom = centre(*lower)
                right, top = centre(*upper)
                if name == "top":
                    self.dimension(bottom - 24, left, right, bottom, fmt(span[axes[0]]))
                if name in {"top", "front"}:
                    self.dimension(left - 26, bottom, top, left, fmt(span[axes[1]]), vertical=True)
            if name == "top":
                self.opening_marks(info["openings"], centre, s)
                cut = spec["section"]
                if cut and cut["axis"] in {"x", "y"}:
                    if cut["axis"] == "x":
                        p = centre(cut["at_mm"], bounds[1])
                        q = centre(cut["at_mm"], bounds[4])
                        p, q = (p[0], p[1] - 11), (q[0], q[1] + 11)
                    else:
                        p = centre(bounds[0], cut["at_mm"])
                        q = centre(bounds[3], cut["at_mm"])
                        p, q = (p[0] - 11, p[1]), (q[0] + 11, q[1])
                    self.path([[p, q]], lambda a, b: (a, b), hidden=True)
                    self.text(p[0] + 4, p[1] - 10, "A", 11, ink=TEAL, bold=True)
                    self.text(q[0] + 4, q[1] + 3, "A", 11, ink=TEAL, bold=True)
            if name == "front" and spec["section"] and spec["section"]["axis"] == "z":
                at = spec["section"]["at_mm"]
                p, q = centre(bounds[0], at), centre(bounds[3], at)
                self.path([[p, q]], lambda a, b: (a, b), hidden=True)
                self.text(p[0] - 13, p[1] - 3, "A", 11, ink=TEAL, bold=True)
                self.text(q[0] + 7, q[1] - 3, "A", 11, ink=TEAL, bold=True)
        self.line(594, 115, 594, 724)
        self.line(MARGIN, 392, RIGHT, 392)
        checks = info["span_checks"]
        if checks:
            for index, check in enumerate(checks):
                label = "PASS" if check["passed"] else "OUT OF TOLERANCE"
                val = f"{check['axis'].upper()}  {fmt(check['actual_mm'])} / {fmt(check['nominal_mm'])} ± {fmt(check['tolerance_mm'])}  {label}"
                self.text(
                    MARGIN + index * 310,
                    88,
                    val,
                    11,
                    ink=TEAL if check["passed"] else AMBER,
                    bold=True,
                )
        else:
            self.text(MARGIN, 88, "Overall dimensions from STEP extents", 11, ink=MUTED)
        self.footer(info)

    def opening_marks(self, rows, centre, scale):
        # Dense hole patterns still get their full exact ordinate table.
        if len(rows) > 16:
            return
        for row in rows:
            x, y = centre(*row["center_mm"][:2])
            radius = row["diameter_mm"] * scale / 2
            arm = max(3, min(14, radius + 2))
            self.line(x - arm, y, x + arm, y, TEAL, 0.6)
            self.line(x, y - arm, x, y + arm, TEAL, 0.6)
            self.text(x + radius * 0.8 + 5, y + radius * 0.8 + 4, row["id"], 8, ink=TEAL, bold=True)

    def section(self, spec, info, section, paths):
        row = info["section"]
        name = title_of(spec, info)
        self.header(name + "  /  Section A-A", f"{row['axis'].upper()} = {fmt(row['at_mm'])} mm")
        x0, y0, _, x1, y1, _ = extents(section)
        w, h = x1 - x0, y1 - y0
        s = min(725 / w, 464 / h)

        def project(x, y):
            return 466 + (x - (x0 + x1) / 2) * s, 398 + (y - (y0 + y1) / 2) * s

        # The section consists of oriented closed boundaries. Use odd-even fill so
        # an internal loop stays an opening even when wires have different orientations.
        fill = self.c.beginPath()
        for wire in section.Wires():
            edges = wire.Edges()
            segments = []
            for edge in edges:
                if edge.geomType() == "LINE":
                    points = (edge.startPoint(), edge.endPoint())
                else:
                    points, _ = edge.sample(0.015)
                segments.append([(p.x, p.y) for p in points])
            start = segments.pop(0)
            joined = start[:]
            while segments:
                x, y = joined[-1]
                distance, index, reversed_edge = min(
                    (math.hypot(px - x, py - y), i, reverse)
                    for i, points in enumerate(segments)
                    for reverse, (px, py) in enumerate((points[0], points[-1]))
                )
                if distance > 1e-5:
                    raise ValueError("Section curves could not assemble a filled boundary")
                segment = segments.pop(index)
                joined.extend(segment[-2::-1] if reversed_edge else segment[1:])
            fill.moveTo(*project(*joined[0]))
            for point in joined[1:]:
                fill.lineTo(*project(*point))
            fill.close()
        self.c.setFillColor(PALE)
        self.c.drawPath(fill, fill=1, stroke=0, fillMode=0)
        self.path(paths, project)
        bottom_x, bottom_y = project(x0, y0)
        top_x, top_y = project(x1, y1)
        self.dimension(bottom_y - 24, bottom_x, top_x, bottom_y, fmt(w))
        self.dimension(bottom_x - 25, bottom_y, top_y, bottom_x, fmt(h), vertical=True)
        self.text(884, 665, "SECTION GEOMETRY", 13, ink=TEAL, bold=True)
        self.text(884, 629, f"{row['closed_loops']} closed boundaries", 12)
        axes = {
            "x": "+Y horizontal · +Z up",
            "y": "+X horizontal · +Z up",
            "z": "+X horizontal · +Y up",
        }
        self.text(884, 602, axes[row["axis"]], 12)
        if result := row.get("dxf_readback"):
            self.text(884, 560, f"{result['entities']} DXF entities verified", 12)
            self.text(884, 534, "DXF role: section reference", 12, ink=MUTED)
        self.notes(spec, 884, 465)
        self.footer(info)

    def openings(self, spec, info):
        # A drawing with notes but no section/table still needs a place to show them.
        rows = info["openings"]
        chunks = [rows[i : i + 24] for i in range(0, len(rows), 24)]
        if not chunks and spec["notes"] and not spec["section"]:
            chunks = [[]]
        for index, chunk in enumerate(chunks, 1):
            label = "Circular openings" if rows else "Drawing notes"
            self.header(
                title_of(spec, info) + "  /  " + label,
                f"PART COORDINATES  /  {index} OF {len(chunks)}",
            )
            if chunk:
                columns = (62, 187, 326, 465, 604)
                self.c.setFillColor(PALE)
                self.c.rect(MARGIN, 689, 705, 28, fill=1, stroke=0)
                for x, value in zip(columns, ("ID", "X", "Y", "Z", "DIAMETER"), strict=True):
                    self.text(x, 699, value, 11, ink=TEAL, bold=True)
                for i, row in enumerate(chunk):
                    y = 668 - 23 * i
                    values = (
                        row["id"],
                        *[fmt(v) for v in row["center_mm"]],
                        fmt(row["diameter_mm"]),
                    )
                    for x, value in zip(columns, values, strict=True):
                        self.text(x, y, value, 12)
                    self.line(MARGIN, y - 7, 747, y - 7, weight=0.35)
                self.text(785, 695, "TOP FACE OPENINGS", 13, ink=TEAL, bold=True)
                self.text(785, 664, "Centres use the part's STEP origin.", 12)
                self.text(785, 638, "Diameters describe the upper opening.", 12)
            self.notes(spec, 785 if chunk else MARGIN, 581 if chunk else 696)
            self.footer(info)

    def notes(self, spec, x, y):
        from reportlab.lib.utils import simpleSplit

        if not spec["notes"]:
            return
        self.text(x, y, "DRAWING NOTES", 13, ink=TEAL, bold=True)
        y -= 26
        for note in spec["notes"]:
            for text in simpleSplit(note, "Helvetica", 11, RIGHT - x):
                self.text(x, y, text, 11, ink=MUTED)
                y -= 16
            y -= 8

    def finish(self):
        if self.page != self.pages:
            raise ValueError("Drawing sheet count changed while composing the PDF")
        self.c.save()

    def inspection(self, spec, info):
        pattern = info["opening_inspection"]
        if not pattern:
            return
        rows = pattern["checks"]
        for start in range(0, len(rows), 20):
            self.header(
                title_of(spec, info) + "  /  Mating pattern", "PART XY  /  CIRCULAR TOP OPENINGS"
            )
            status = "MATCH" if pattern["passed"] else "BLOCKED"
            self.text(MARGIN, 702, status, 15, ink=TEAL if pattern["passed"] else AMBER, bold=True)
            self.text(
                165,
                702,
                "XY error is radial from nominal. Size tolerance is bilateral. See the opening table for CAD coordinates.",
                12,
            )
            columns = (48, 202, 337, 471, 587, 699, 829, 955, 1040)
            self.c.setFillColor(PALE)
            self.c.rect(MARGIN, 649, RIGHT - MARGIN, 31, fill=1, stroke=0)
            for x, label in zip(
                columns,
                (
                    "REQUIREMENT",
                    "NOMINAL X",
                    "NOMINAL Y",
                    "DIA.",
                    "SIZE +/-",
                    "XY LIMIT",
                    "XY ERROR",
                    "CAD ID",
                    "RESULT",
                ),
                strict=True,
            ):
                self.text(x, 660, label, 10, ink=TEAL, bold=True)
            for i, row in enumerate(rows[start : start + 20]):
                y = 629 - i * 25
                cells = (
                    row["name"],
                    *[
                        f"{row[key]:.8g}"
                        for key in (
                            "x_mm",
                            "y_mm",
                            "diameter_mm",
                            "diameter_tolerance_mm",
                            "center_tolerance_mm",
                        )
                    ],
                    f"{row['center_error_mm']:.8g}" if row["actual"] else "-",
                    row["actual"]["id"] if row["actual"] else "-",
                    row["status"].replace("_", " ").upper(),
                )
                for x, value in zip(columns, cells, strict=True):
                    self.text(x, y, value, 9, ink=INK if row["passed"] else AMBER)
                self.line(MARGIN, y - 7, RIGHT, y - 7, weight=0.35)
            self.text(
                MARGIN,
                111,
                f"Unassigned CAD openings   /   {len(pattern['unmatched'])}     See drawing-report.json for full precision, unmatched IDs and candidate matches.",
                11,
                ink=MUTED,
            )
            self.text(
                MARGIN,
                86,
                "This check covers the upper edge of each circular opening. Depth, thread, datum alignment and as-built dimensions require separate checks.",
                11,
                ink=MUTED,
            )
            self.footer(info)

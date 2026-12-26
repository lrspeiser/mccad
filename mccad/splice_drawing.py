"""Ordinate drawing from the verified matched pattern. DXF controls cut geometry."""

from xml.sax.saxutils import escape


def draw(root, spec, p, rivet, step_sha):
    ink, teal, muted, line = "#102e46", "#087e84", "#4f697a", "#a4b8c3"
    length, w, span = p["length_mm"], spec.width_mm, spec.span_mm
    start = span - length
    s = min(730 / span, 363 / w)
    x0, y0 = 433 - span * s / 2, 359 + w * s / 2

    def xy(x, y):
        return x0 + x * s, y0 - y * s

    buf = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1300" height="812" viewBox="0 0 1300 812">',
        "<title>Aluminum lap joint · hole location and inspection datums</title>",
        '<rect width="1300" height="812" fill="#f6fafb"/>',
    ]

    def text(x, y, string, size=17, color=ink, bold=0, anchor="start"):
        buf.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-family="Arial, sans-serif" font-weight="{700 if bold else 400}" fill="{color}" text-anchor="{anchor}">{escape(str(string))}</text>'
        )

    def rule(x, y, a, b, color=line):
        buf.append(f'<path d="M{x} {y}L{a} {b}" stroke="{color}" stroke-width="1.5"/>')

    def horizontal(a, b, y, label):
        rule(a, y, b, y, muted)
        for xx in (a, b):
            rule(xx - 4, y + 5, xx + 4, y - 5, muted)
        text((a + b) / 2, y - 11, label, 16, ink, 1, "middle")

    text(34, 52, "Outpace", 32, ink, 1)
    text(195, 50, "Matched panel holes", 25, teal, 1)
    text(1262, 49, "ENGINEERING REVIEW    /    mm    /    DO NOT SCALE", 16, muted, 1, "end")
    for y in (82, 643, 751):
        rule(31, y, 1269, y)
    rule(863, 82, 863, 643)
    text(34, 119, "01   /   PLAN VIEW", 17, teal, 1)
    top = y0 - w * s
    x1 = x0 + span * s
    for x, size, c in [
        (0, start, "#d8edf0"),
        (start, p["overlap_mm"], "#b4d8d7"),
        (length, start, "#dfe6ee"),
    ]:
        buf.append(
            f'<rect x="{x0 + x * s}" y="{top}" width="{size * s}" height="{w * s}" fill="{c}" stroke="{ink}" stroke-width="1.4"/>'
        )
    horizontal(x0, x1, top - 22, f"{span:g} overall")
    rule(x0 - 16, y0, x0 - 16, top, muted)
    for yy in (top, y0):
        rule(x0 - 21, yy, x0 - 12, yy, muted)
    text(x0 - 24, top + w * s / 2, f"{w:g}", 15, ink, 1, "end")
    horizontal(x0 + start * s, x0 + length * s, y0 + 46, f"{p['overlap_mm']} lap")
    for name, xx in [("UPPER", start / 2), ("LOWER", length + start / 2)]:
        text(x0 + xx * s, y0 - w * s / 2, name, 15, muted, 1, "middle")
    for x, name in [(0, "A"), (start, "B")]:
        u, v = xy(x, 0)
        buf.append(f'<path d="M{u} {v}l-6 10h12Z" fill="{ink}"/>')
        text(u - 14, v + 18, name, 16, ink, 1)
    for k in spec.keepouts:
        x, y = xy(k.x_mm, k.y_mm)
        buf.append(
            f'<circle cx="{x}" cy="{y}" r="{s * k.radius_mm}" stroke="#bd7141" stroke-width="2" fill="none" stroke-dasharray="5 4"/>'
        )
    for i, (x, y) in enumerate(p["holes_mm"]):
        u, v = xy(x, y)
        r = rivet.drill_mm * s / 2
        buf.append(
            f'<circle cx="{u}" cy="{v}" r="{r}" stroke="{ink}" fill="white" stroke-width="1.8"/>'
        )
        rule(u - r - 3, v, u + r + 3, v, ink)
        rule(u, v - r - 3, u, v + r + 3, ink)
        text(
            u + (r + 6 if x >= span / 2 else -r - 6),
            v + 5,
            i,
            14,
            ink,
            1,
            "start" if x >= span / 2 else "end",
        )
    text(
        35,
        619,
        "A  Upper origin      B  Lower origin      +X right      +Y up"
        + ("      Dashed ring = tool exclusion" if spec.keepouts else ""),
        15,
        muted,
    )
    text(888, 119, "02   /   MATCH DRILL", 17, teal, 1)
    text(
        888,
        157,
        f"{p['count']} × Ø{rivet.drill_mm:g} ±{spec.hole_tolerance_mm:g}  THRU BOTH",
        21,
        ink,
        1,
    )
    for x, label in zip(
        (905, 1005, 1106, 1216), ("ID", "X from A", "X from B", "Y both"), strict=True
    ):
        text(x, 205, label, 15, muted, 1, "middle")
    for i, (x, y) in enumerate(p["holes_mm"]):
        rule(888, 216 + 36 * i, 1258, 216 + 36 * i)
        for col, val in zip((905, 1005, 1106, 1216), (i, x, x - start, y), strict=True):
            text(col, 241 + 36 * i, f"{val:g}", 17, ink, 0, "middle")
    text(888, 479, "03   /   STOCK  ·  6061-T6", 17, teal, 1)
    for j, (key, t) in enumerate([("Upper", spec.upper_mm), ("Lower", p["lower_mm"])]):
        text(
            888,
            514 + 32 * j,
            f"{key}      {length:g} × {w:g} × {t:g}   (t ±{spec.sheet_tolerance_mm:g})",
        )
    text(888, 591, f"{p['count']} ×  POP {rivet.sku}", 22, ink, 1)
    text(888, 619, "Set from upper side. Check blind access.", 16, muted)
    text(
        35,
        684,
        f"Clamp panels at the indicated overlap. Match drill and deburr. Check position within {spec.position_tolerance_mm:g} radial and layer mismatch ≤ {spec.mismatch_mm:g}.",
        17,
        ink,
    )
    text(
        35,
        720,
        "Read inspection.csv in the common A frame. Confirm blank tolerances, material and tooling before manufacture.",
        17,
        muted,
    )
    text(35, 789, "ASSEMBLY STEP    /    SHA-256    " + step_sha, 14, muted, 1)
    text(1260, 789, "01   /   01", 15, teal, 1, "end")
    (root / "layout.svg").write_text("\n".join(buf + ["</svg>"]) + "\n")

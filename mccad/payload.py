"""Sized payload platform for a fitted swerve robot."""

from itertools import product
from math import pi

from .requirements import Check

THICKNESS = (3.175, 4.763, 6.350)
HEIGHT = (184.15, 196.85, 209.55)
POST_DIAMETER = 19.05
AXIAL_DEPTH = 12.7
HOLE = 5.3
BORE = 5.0
SLOT = (34.0, 6.4)
DECK_MARGIN = (50, 48)
AL = 69_000
G = 9.80665


def options(payload):
    size = payload.model_dump()
    for thickness, height, anchor_y in product(THICKNESS, HEIGHT, (54, 61)):
        yield size | {"thickness_mm": thickness, "post_mm": height, "anchor_y_mm": anchor_y}


def outline(p):
    return (p["width_mm"] + DECK_MARGIN[0], p["depth_mm"] + DECK_MARGIN[1], p["thickness_mm"])


def anchors(p):
    return list(
        product(
            (-outline(p)[0] / 2 + 12, outline(p)[0] / 2 - 12), (-p["anchor_y_mm"], p["anchor_y_mm"])
        )
    )


def straps(p):
    return (-p["width_mm"] / 4, p["width_mm"] / 4)


def half_run(p):
    return p["depth_mm"] / 2 + 2.5


def load_cases(p, z_floor):
    """Independent tray bending and support demand with stated load sharing."""
    w, d, t = outline(p)
    span = w - 24
    # Reserve 60 mm of transverse sheet for the slots and conservatively use a
    # centered strip up to 100 mm wide for the vertical tray calculation.
    inertia = min(d - 60, 100) * t**3 / 12
    post_i = pi * (POST_DIAMETER**4 - BORE**4) / 64
    vertical = p["mass_kg"] * G * p["vertical_g"]
    lateral = p["mass_kg"] * G * p["lateral_g"]
    two_post_share = lateral / 2
    return {
        "top_mm": z_floor + p["post_mm"] + t + p["height_mm"] + 1.6,
        "deck_sag_mm": vertical * span**3 / (48 * AL * inertia),
        "deck_stress_mpa": vertical * span * t / (8 * inertia),
        "post_bending_mpa": two_post_share * p["post_mm"] * POST_DIAMETER / (2 * post_i),
        "shear_per_mount_n": two_post_share,
        "mount_shank_shear_mpa": two_post_share / (pi * 4.826**2 / 4),
        "equivalent_vertical_load_n": vertical,
        "equivalent_lateral_load_n": lateral,
        "assumed_support_span_mm": span,
        "scope": "Separate nominal load screens. Simply supported center-loaded tray strip. Two posts share lateral load as cantilevers. Uses shank area. Pan deflection, threads, clamp slip, tip, straps, impacts and fatigue need separate checks.",
    }


def checks(p, datum):
    load = load_cases(p, datum)
    return [
        Check("payload_top_mm", load["top_mm"], p["max_top_mm"]),
        Check("payload_deck_sag_mm", load["deck_sag_mm"], p["max_sag_mm"]),
        Check("payload_deck_stress_mpa", load["deck_stress_mpa"], 60),
        Check("payload_post_bending_mpa", load["post_bending_mpa"], 60),
    ]


def lathe_sheet(root, payload):
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.pdfgen import canvas

    length = payload["post_mm"]
    c = canvas.Canvas(str(root / "cargo-post.pdf"), pagesize=landscape(letter), invariant=True)
    c.setTitle("Outpace payload post drawing")
    c.setFont("Helvetica-Bold", 19)
    c.drawString(46, 549, "Payload platform post")
    c.setFont("Helvetica", 12)
    c.drawString(46, 521, "4 identical parts   /   6061-T6 round bar   /   millimetres")
    c.rect(106, 307, 404, 61)
    c.circle(623, 336, 30.5)
    c.circle(623, 336, 8)
    c.setDash(5, 4)
    for y in (328, 344):
        c.line(106, y, 138, y)
        c.line(478, y, 510, y)
    c.setDash()
    c.line(106, 292, 510, 292)
    for x in (106, 510):
        c.line(x, 284, x, 300)
    c.drawCentredString(308, 273, f"{length:.2f} mm face to face")
    c.drawString(46, 224, "Face both ends of 19.05 mm diameter bar. Deburr the outside edges.")
    c.drawString(
        46, 201, "Drill and tap #10-32 blind on axis at both ends. Target 9.6 mm usable thread."
    )
    c.drawString(
        46, 178, "The STEP shows 5 mm diameter x 12.7 mm thread relief envelopes at both ends."
    )
    c.drawString(
        46, 155, "Verify tap depth and screw engagement with the completed stack before machining."
    )
    c.drawString(46, 93, "Review drawing. Use the numeric dimensions. Diagram is schematic.")
    c.save()

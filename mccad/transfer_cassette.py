"""Parameterized Mixtape cross-feed cassette for CAD fit and service studies."""

from dataclasses import dataclass
from math import pi

import cadquery as cq

from .mixtape import box

DRIVE_X = -278.0
RAMP_X = 209.55
BEARING_OD = 19.0
SHAFT_D = 10.0
DRUM_OD = 42.0
BELT_THICKNESS = 3.0
BELT_WIDTH = 78.0


@dataclass(frozen=True)
class Cassette:
    idler_x: float = 167.0
    center_y: float = -84.0
    adjustment_mm: float = 3.0
    support_width_mm: float = 12.0
    speed_m_s: float = 1.2

    @property
    def belt_mm(self):
        return 2 * (self.idler_x - DRIVE_X) + pi * (DRUM_OD + BELT_THICKNESS)

    def validate(self):
        if not 88 <= self.idler_x <= 194 or not -96 <= self.center_y <= -75:
            raise ValueError("cassette is outside its modeled mounting envelope")
        if not 1 <= self.adjustment_mm <= 5 or not 6 <= self.support_width_mm <= 20:
            raise ValueError("cassette mechanism is outside its modeled service envelope")
        if not 0.3 <= self.speed_m_s <= 2.0:
            raise ValueError("speed is outside the modeled range")


def fixed_box(x, y, z, length, width, height):
    return box(x, y - width / 2, z, length, width, height)


def hole(diameter, x, y, z, height):
    return cq.Solid.makeCylinder(diameter / 2, height, (x, y, z))


def capsule(a, b, y, radius, z, h):
    return (
        cq.Workplane("XY", origin=((a + b) / 2, y, z))
        .slot2D(b - a + 2 * radius, 2 * radius)
        .extrude(h)
        .val()
    )


def solids(params, takeup_mm=0.0):
    params.validate()
    if abs(takeup_mm) > params.adjustment_mm:
        raise ValueError("idler lies outside take-up travel")
    x0 = DRIVE_X
    x1 = params.idler_x + takeup_mm
    y = params.center_y
    lo = 121.0
    hi = 215.0
    length = params.idler_x - x0 + 54
    radius = DRUM_OD / 2
    ring = capsule(x0, x1, y, radius + BELT_THICKNESS, 132, BELT_WIDTH)
    yield "belt-envelope", ring.cut(capsule(x0, x1, y, radius, 130, BELT_WIDTH + 4))
    for key, x in [("drive", x0), ("idler", x1)]:
        yield key + "-drum", hole(DRUM_OD, x, y, 131, 80).cut(hole(SHAFT_D, x, y, 120, 106))
        yield key + "-shaft", hole(SHAFT_D, x, y, 114, 113)
        for level, z in [("low", lo), ("high", hi)]:
            bearing = hole(BEARING_OD, x, y, z, 5).cut(hole(SHAFT_D, x, y, z - 1, 7))
            yield key + "-" + level + "-bearing-envelope", bearing
        for end, z in [("low", 116.5), ("high", 222.0)]:
            collar = hole(15.0, x, y, z, 3).cut(hole(SHAFT_D, x, y, z - 1, 5))
            yield key + "-" + end + "-collar-envelope", collar

    for level, z in [("low", lo), ("high", hi)]:
        plate = fixed_box(x0 - 30, y, z, length, 55, 6)
        takeup = capsule(
            params.idler_x - params.adjustment_mm,
            params.idler_x + params.adjustment_mm,
            y,
            11.4,
            z - 1,
            8,
        )
        plate = plate.cut(hole(BEARING_OD, x0, y, z - 1, 8)).cut(takeup)
        for x in (-247.0, -176.0):
            plate = plate.cut(hole(4.5, x, y - 16.0, z - 1.0, 8))
        yield level + "-plate", plate
        # Moving carrier keys fill the transverse slot without occupying bearing space.
        for key, shift in [("left", -9.5), ("right", 9.5)]:
            block = fixed_box(x1 - 4, y + shift, z, 8, 1.6, 5)
            yield f"{level}-idler-key-{key}", block.cut(hole(BEARING_OD, x1, y, z - 1, 7))

    for tag, x in [("left", -247.0), ("right", -176.0)]:
        hanger = fixed_box(x - 3.0, y - 16.0, 221, 6, 18, 63.099)
        yield tag + "-hanger", hanger.cut(hole(4.5, x, y - 16.0, 220, 66))
    yield "motor-envelope", hole(50.0, x0, y, 35, 65)
    yield "motor-flange", fixed_box(x0 - 25, y, 100, 50, 54, 5).cut(hole(18.0, x0, y, 99, 7))
    yield "drive-coupler-envelope", hole(15.0, x0, y, 105, 9)

    yield "return-guard", fixed_box(x0 - 20, y - 30.5, 130, length - 22, 2.5, 82)
    # Positive support below the ball centerline on the transfer run.
    yield "support-guide", fixed_box(81, y + 99.057, 91, RAMP_X - 81, params.support_width_mm, 7)

"""Render seats from the fitted base and pause for its measured clearance conflict."""

import argparse
import json
from pathlib import Path

BASE = Path(__file__).parents[1] / "outfit" / "results"


def finishes():
    return {
        k: (v, metal, 0.34)
        for metal, colors in [
            (
                0.68,
                {
                    "pan": "8298ad",
                    "brace": "0c999a",
                    "switchplate": "889eae",
                    "bridge": "9babbf",
                    "endstop": "92b2ce",
                    "sill": "92b2ce",
                    "post_bridge": "758897",
                    "post_switchplate": "758897",
                    "inch25": "e5af5a",
                    "inch35": "edb659",
                    "inch15": "edb659",
                    "quarter": "dbac5f",
                },
            ),
            (
                0.08,
                {
                    "pad_x": "b62836",
                    "pad_y": "b62836",
                    "back_x": "b88a5c",
                    "back_y": "b88a5c",
                    "strap": "ffb02a",
                    "battery": "283345",
                    "breaker": "cc4c27",
                    "systemcore": "14636d",
                    "pdh": "1c2838",
                    "rsl": "ffa21c",
                    "vh109": "172936",
                    "tie": "8a9195",
                    "fault": "db3024",
                },
            ),
        ]
        for k, v in colors.items()
    }


def frames(src, dest, scene, items, add):
    from mathutils import Vector
    from PIL import Image

    from examples.film.access_render import framing
    from examples.film.render import SCALE
    from examples.film.replay import still, view
    from mccad.sequence import sample

    fault = json.loads((BASE / "interference.json").read_text())
    # Isolate only the features in contact. Each comparison uses the original seat.
    add(
        src / "part-brace.stl",
        "fault",
        [("old_" + k, v, None) for k, v in fault["placements"].items() if k.startswith("brace_")],
    )
    wide = (343, 343, 109, -63, 29, 1180)
    keys = [
        (0, 343, 343, 115, -84, 39, 1150),
        (3, *wide),
        (6, 343, 343, 86, -53, 12, 1090),
        (10, 343, 343, 114, -41, 25, 1100),
        (12.4, 343, 343, 91, -42, -16, 1155),
        (14, 343, 343, 84, -58, -32, 1180),
        (15.15, 343, 343, 86, -79, -40, 890),
        (16.3, 343, 343, 100, -85, 50, 1250),
        (18.8, 343, 343, 127, -95, 67, 1255),
        (21.9, 343, 343, 146, -62, 42, 1280),
        (23.9, 343, 343, 121, -52, 28, 1395),
        (26.3, 343, 343, 120, -35, 24, 1355),
        (29, 343, 343, 138, -56, 31, 1355),
    ]
    for i in range(33 * 18):
        path = dest / f"frame-{i:03}.png"
        if path.exists():
            continue
        t = i / 18
        inspect = 15 <= t < 19
        wrong = 15 <= t < 17
        clock = t if t < 15 else t - 4
        x, y, z, a, e, w = (343, 343, 99, -69, -48, 465) if inspect else framing(keys, clock)
        center = Vector([x, y, z])
        view(scene, center, a, e, w)
        active = []
        for ob, point, track in items:
            if inspect:
                if not ob.name.startswith(("hold_", "old_" if wrong else "brace_")):
                    continue
                move = (0, 0, 0)
            elif track is None:
                continue
            else:
                pose = sample(track, clock)
                if pose is None:
                    continue
                move = pose[0]
            ob.location = (point + Vector(move) - center) * SCALE
            active.append(ob)
        if active:
            still(scene, path, active)
        else:
            Image.new("RGBA", (1040, 672)).save(path)


def encode(src, dest, out):
    from examples.film.access import still, write
    from examples.film.encode import TEAL
    from examples.film.replay import RED

    shop = json.loads((src / "drawing-check.json").read_text())
    initial = json.loads((BASE / "interference.json").read_text())["conflicts"]
    hit = shop["strap_checks"]
    gap = min(x["final_distance_mm"] for x in hit)
    fit = json.loads((src / "vendor-fit.json").read_text())
    if fit["unexpected"] or len(hit) != len(initial) or any(x["final_volume_mm3"] > 0 for x in hit):
        raise ValueError("fit has changed")
    stages = [
        (
            3.2,
            "01    /    FRAME",
            "A square start",
            ["27 × 27 in frame", "Two drilling directions", "3.175 mm tube walls"],
            "The four rails come from Outpace’s cut list. The new side holes take the bumpers.",
        ),
        (
            5,
            "02    /    ROUTER",
            "Corner gussets",
            ["4 aluminum plates", "10 holes per corner", "12.7 mm inside radius"],
            "The router cuts four identical gussets from the same sheet as the belly pan.",
        ),
        (
            9.4,
            "03    /    SUPPLIER CAD",
            "WCP Swerve X2",
            ["4 tube-mount modules", "90 bodies per module", "2 Kraken X60s per wheel"],
            "The module surfaces come from WCP’s STEP. Outpace places each module on its steering axis.",
        ),
        (
            12.4,
            "04    /    CONNECTIONS",
            "Forty fasteners",
            ["Gusset, tube, module", "40 aligned screw axes", "3.175 mm tip projection"],
            "The modeled screws pass through both walls and engage the mounting plates.",
        ),
        (
            15,
            "05    /    BELOW THE FRAME",
            "Removable pan",
            [
                "6061-T6 aluminum",
                "42 holes and 4 slots",
                "14 rail connections",
                "2 square-tube braces",
            ],
            "The underside carries the battery load. Four corner cutouts leave room for the modules.",
        ),
        (
            17,
            "06    /    REJECTED FIT",
            "Straps hit braces",
            [
                f"{len(initial)} solid intersections",
                f"{hit[0]['first_volume_mm3']:,.0f} mm³ at each crossing",
                "Original rows at ±25.4 mm",
            ],
            "The first brace locations cut through both battery straps. Other parts are hidden for this check.",
        ),
        (
            19,
            "07    /    CORRECTED FIT",
            "Move both braces",
            [
                "Shift each by 63.5 mm",
                "Re-drill pan and rails",
                f"{gap:.1f} mm clear",
                "Zero strap intersections",
            ],
            "Outpace intersects the corrected solids again and measures the nearest gap.",
        ),
        (
            21.35,
            "08    /    ON THE PAN",
            "Mount controls",
            ["4 stops for the battery", "REV power hub at left", "Systemcore at right"],
            "The control models show mounting patterns and clearance envelopes. Check the delivered parts.",
        ),
        (
            24.3,
            "09    /    ACCESS",
            "Raise the decks",
            [
                "Radio and signal light",
                "152.4 mm front posts",
                "120 A disconnect",
                "76.2 mm rear posts",
            ],
            "Keep the disconnect accessible and the signal light visible. Cable routes still need a physical check.",
        ),
        (
            26,
            "10    /    RETENTION",
            "Restrain the pack",
            ["12 V battery", "Two webbing loops", "Four guarded slots"],
            "The straps wrap under the pan. Check buckle overlap, terminal insulation and retention on hardware.",
        ),
        (
            29.72,
            "11    /    PERIMETER",
            "Four bumpers",
            ["Plywood backers", "63.5 mm PE pads", "8 recessed tee nuts", "Red cover color shown"],
            "The front and rear pads wrap the corners. Fabric seams and team markings are omitted.",
        ),
        (
            34,
            "12    /    STEP READBACK",
            "Drive base",
            [
                f"{fit['step_verified_solids']} valid solids",
                "0 unexpected overlaps",
                f"{shop['dxf_readback']} DXFs reimported",
                "Wiring plan in CSV",
            ],
            "This is a CAD fit check. Bench tests, wiring and inspection are still required.",
        ),
    ]

    def frame(i):
        t = i / 18
        _, sec, heading, lines, foot = next(s for s in stages if t < s[0])
        return (
            "WCP X2    /    From rails to a fitted drive base",
            foot,
            sec,
            heading,
            lines,
            RED if 15 <= t < 17 else TEAL,
            still(dest, "frame", i),
        )

    write(out, 33, frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("src", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--device", default="CPU")
    parser.add_argument("--encode", type=Path)
    args = parser.parse_args()
    if args.encode:
        encode(args.src, args.dest, args.encode)
    else:
        from examples.film.swerve import render

        render(args.src, args.dest, args.device, True)

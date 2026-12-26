"""Staged motion is illustrative. Seated transforms are from the source and the delta."""

FPS = 12


def animate(scene, objs, items, balls, center, hidden, output):
    import bpy
    from mathutils import Vector

    from .render import SCALE
    from .replay import view

    def ease(t):
        t = max(0, min(1, t))
        return t * t * (3 - 2 * t)

    states = []
    for o, p in zip(objs, items, strict=True):
        k = p["id"]
        group = int(k.split(".")[1]) if k.startswith("1.") else 0
        start, shift = {
            7: (0.05, -350),
            10: (1.6, 420),
            11: (2.55, 540),
            4: (3.65, 430),
            8: (3.65, 430),
            5: (4.55, 520),
            6: (5.75, 410),
            9: (5.75, 410),
            1: (6.5, 220),
            2: (6.5, 220),
            3: (6.5, 220),
            0: (11.4, -440)
            if k.startswith(
                (
                    "added-drive",
                    "added-idler",
                    "added-motor",
                    "added-hanger",
                    "added-belt",
                    "added-top",
                    "added-bottom",
                )
            )
            else (12.5, 490),
        }[group]
        states.append((o, o.location.copy(), start, shift, k in hidden, group))
    seats = [(o, o.location.copy()) for o in balls]
    for i in range(16 * FPS):
        path = output / f"{i:03}.png"
        if path.exists():
            continue
        t = i / FPS
        v = ease(t / 8)
        view(
            scene,
            center,
            -54 - 71 * v,
            37 + 15 * ease((t - 7) / 3) - 14 * ease((t - 13) / 3),
            1840 - 90 * v,
        )
        for o, pos, start, d, gone, g in states:
            lift = ease((t - 9.2) / 1.7) if gone else 0
            o.hide_render = t < start or lift >= 1
            if not o.hide_render:
                o.location = pos + Vector(
                    (
                        0,
                        0,
                        SCALE
                        * (
                            d * (1 - ease((t - start) / 1.08))
                            + lift * (550 if g in [9, 5, 11] else -410)
                        ),
                    )
                )
        for j, (o, pos) in enumerate(seats):
            off = 14.05 + j * 0.43
            o.hide_render = t < off
            o.location = pos + Vector((0, 0, 3 * (1 - ease((t - off) / 0.82))))
        scene.render.filepath = str(path.resolve())
        bpy.ops.render.render(write_still=True)


def encode(root):
    import subprocess
    from pathlib import Path

    from PIL import Image, ImageDraw

    from .encode import INK, SLATE, TEAL, font, studio

    stills = root / "final-render"
    output = Path("examples/mixtape/results")
    output.mkdir(parents=True, exist_ok=True)
    bg = studio(1600, 842)
    d = ImageDraw.Draw(bg)
    d.text((58, 43), "TEAM 971    /    MIXTAPE     •     2026", fill=TEAL, font=font(20, True))
    d.text(
        (1542, 43),
        "Outpace     /     12      +      DESIGN STUDY",
        fill=SLATE,
        font=font(19, True),
        anchor="ra",
    )
    for i, (name, title, cap) in enumerate(
        [
            ("dual", "Original   /   Two turrets", "Team 971 championship assembly"),
            (
                "loaded",
                "Proposal   /   One turret",
                "Teal parts form a tray for two more FUEL positions",
            ),
        ]
    ):
        with Image.open(stills / (name + ".png")) as im:
            im = im.convert("RGBA").resize((766, 667), Image.Resampling.LANCZOS)
            bg.paste(im, (18 + i * 800, 63), im)
        d.text((400 + i * 800, 749), title, fill=INK, font=font(29, True), anchor="mm")
        d.text((400 + i * 800, 791), cap, fill=SLATE, font=font(20), anchor="mm")
    bg.save(output / "comparison.png")
    timeline = [
        (
            0,
            "SOURCE STEP",
            "Start with the chassis",
            "The frame and drivetrain come from|Team 971’s championship assembly.",
        ),
        (
            1.65,
            "SOURCE STEP",
            "Build the ball path",
            "The intake feeds the center hopper.|Two ramps split the flow.",
        ),
        (
            4.6,
            "SOURCE STEP",
            "Seat the turrets",
            "Both turrets share a support plate.|The release includes their drive parts.",
        ),
        (
            7.5,
            "IMPORT CHECK",
            "2,110 placements",
            "Outpace reused 788 body definitions.|31 placements failed solid validation.",
        ),
        (
            9.2,
            "DESIGN CHANGE",
            "Open one side",
            "Remove the second turret, its ramp|and the two-way separator.",
        ),
        (
            11.35,
            "DESIGN CHANGE",
            "Add a cross-feed belt",
            "Route toward the remaining ramp.|The drive is a layout model.",
        ),
        (
            12.7,
            "DESIGN CHANGE",
            "Install the tray",
            "The tray has an 18% grade, side walls|and a removable gate.",
        ),
        (
            14.1,
            "STATIC FIT",
            "Two new positions",
            "Two 150 mm balls fit where the|second turret used to sit.",
        ),
        (
            16,
            "CLEARANCE TEST",
            "Move the belt 16 mm",
            "First path    14.53 mm into the ramp|Revised path    0.45 mm clear|Roller compression still needs testing.",
        ),
        (
            19.5,
            "ISOLATED TRAY TEST",
            "Open the gate",
            "Both balls left in 1.5 s in 9 of 9 trials.|Full hopper flow and jam rates remain|unmeasured.",
        ),
        (
            23.5,
            "STEP READBACK",
            "1,495 solids",
            "All 20 new parts passed. 21 inherited|and 6 new validity failures remain.|Review only. Hold fabrication.",
        ),
    ]
    bg = studio(1280, 720)
    normal = {}
    n = 28 * FPS
    with subprocess.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "1280x720",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            "examples/milestones/12-mixtape.mp4",
        ],
        stdin=subprocess.PIPE,
    ) as process:
        for i in range(n):
            t = i / FPS
            idx = sum(1 for row in timeline if row[0] <= t) - 1
            _, section, title, copy = timeline[idx]
            path = (
                root / "final-motion" / f"{i:03}.png"
                if t < 16
                else stills
                / (("transfer" if t < 19.5 else "loaded" if t < 23.5 else "single") + ".png")
            )
            if path not in normal:
                with Image.open(path) as im:
                    model = im.convert("RGBA").resize((718, 624), Image.Resampling.LANCZOS)
                    if t >= 16:
                        normal[path] = model
            else:
                model = normal[path]
            canvas = bg.copy()
            canvas.paste(model, (8, 42), model)
            d = ImageDraw.Draw(canvas)

            def title_at(x, y, txt, size, clr, bold=True, draw=d):
                draw.text((x, y), txt, font=font(size, bold), fill=clr, anchor="lm")

            title_at(45, 43, "Outpace    /    12", 22, TEAL)
            title_at(742, 43, "TEAM 971    /    MIXTAPE    /    2026", 18, SLATE)
            title_at(742, 224, f"{idx + 1:02}    /    " + section, 18, TEAL)
            title_at(742, 286, title, 36, INK)
            for j, line in enumerate(copy.split("|")):
                title_at(742, 350 + 34 * j, line, 22, SLATE, False)
            d.line((45, 654, 1235, 654), "#aec3c9", 3)
            d.line((45, 654, 45 + 1190 * i / (n - 1), 654), TEAL, 4)
            title_at(45, 684, "STEP geometry    /    Staged assembly motion", 17, SLATE, False)
            title_at(1032, 684, "ENGINEERING STUDY", 16, TEAL)
            process.stdin.write(canvas.tobytes())
        process.stdin.close()
        if process.wait():
            raise RuntimeError("ffmpeg failed")


if __name__ == "__main__":
    import sys
    from pathlib import Path

    encode(Path(sys.argv[1]))

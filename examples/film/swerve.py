"""Two interpreters. Mesh the pinned asset with OCCT. Render the bill of materials in Blender."""

import argparse
import json
from pathlib import Path


def mesh(dest):
    import cadquery as cq

    from mccad.swerve_vendor import module

    solids, _ = module()
    groups = {k: [] for k in ("drive", "rubber", "kraken", "ring", "plates", "fork", "electric")}
    for i, s in enumerate(solids):
        key = (
            "plates"
            if i in (0, 1)
            else "rubber"
            if i == 87
            else "kraken"
            if i in (24, 30)
            else "electric"
            if i in (4, 23, 29)
            else "fork"
            if i in (77, 78)
            else "ring"
            if i in (2, 3, 79, 80, 81, 82)
            else "drive"
        )
        groups[key].append(s)
    for k, v in groups.items():
        cq.Compound.makeCompound(v).exportStl(
            str(dest / f"vendor-{k}.stl"), tolerance=0.16, angularTolerance=0.29, relative=False
        )


def render(src, dest, device, fitted=False):
    import bpy
    from mathutils import Matrix, Vector
    from PIL import Image

    from examples.film.access_render import framing
    from examples.film.render import FINISH, SCALE, configure, finish, mesh_from_stl
    from examples.film.replay import still, view
    from mccad.sequence import placement_hash, sample

    plan = json.loads((src / "plan.json").read_text())
    seq = json.loads((src / "sequence.json").read_text())
    if seq["placements_sha256"] != placement_hash(plan):
        raise ValueError("mismatched poses")
    scene = configure(1040, 6, device)
    scene.render.resolution_y = 672
    FINISH.update(
        {
            "cross": ("acc1d2", 0.72, 0.32),
            "side": ("8ca9c6", 0.75, 0.35),
            "gusset": ("138587", 0.52, 0.26),
            "screw": ("ffb349", 0.74, 0.26),
            "drive": ("7588a1", 0.66, 0.38),
            "rubber": ("24292d", 0, 0.72),
            "kraken": ("234157", 0.62, 0.32),
            "ring": ("e5ac59", 0.66, 0.31),
            "plates": ("3e5363", 0.66, 0.3),
            "fork": ("167785", 0.57, 0.32),
            "electric": ("c5692c", 0.45, 0.28),
        }
    )
    if fitted:
        from examples.film.outfit import finishes

        FINISH.update(finishes())
    items = []

    def add(path, group, objects):
        m = mesh_from_stl(path.read_bytes(), group)
        m.materials.append(finish(group))
        for key, pose, track in objects:
            ob = bpy.data.objects.new(key, m)
            scene.collection.objects.link(ob)
            ob.rotation_mode = "QUATERNION"
            ob.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion()
            items.append((ob, Vector(pose["origin"]), track))

    for part in plan["model"]["parts"]:
        add(
            src / f"part-{part}.stl",
            part,
            [
                (k, plan["placements"][k], seq["tracks"][k])
                for k, o in plan["model"]["occurrences"].items()
                if o["part"] == part
            ],
        )
    vendors = sorted(dest.glob("vendor-*.stl"))
    if len(vendors) != 7:
        raise ValueError("mesh the vendor STEP first")
    for path in vendors:
        add(
            path,
            path.stem[7:],
            [(k + path.stem, tr["pose"], tr) for k, tr in seq["module_tracks"].items()],
        )
    # The checked 27-inch example. Aim at the rear left corner to inspect screw insertion.
    keys = [
        (0, 343, 343, 152, -83, 33, 1110),
        (3.3, 343, 343, 139, -66, 32, 1120),
        (5, 343, 343, 125, -61, 26, 1100),
        (7.2, 343, 343, 78, -49, 12, 1110),
        (8.4, 343, 343, 92, -56, 20, 1120),
        (9.65, 85, 85, 149, -132, 41, 384),
        (11.4, 80, 80, 138, -110, 42, 355),
        (12.42, 80, 80, 115, -91, 13, 420),
        (13.35, 87, 87, 109, -81, -26, 440),
        (14.66, 343, 343, 109, -50, 17, 1110),
        (16, 343, 343, 110, -62, 26, 1110),
    ]
    if fitted:
        from examples.film.outfit import frames

        return frames(src, dest, scene, items, add)
    for i in range(288):
        path = dest / f"frame-{i:03}.png"
        if path.exists():
            continue
        t = i / 18
        x, y, z, a, e, w = framing(keys, t)
        center = Vector([x, y, z])
        view(scene, center, a, e, w)
        active = []
        for ob, point, track in items:
            move = sample(track, t)
            if move is None:
                continue
            ob.location = (point + Vector(move[0]) - center) * SCALE
            active.append(ob)
        if active:
            still(scene, path, active)
        else:
            Image.new("RGBA", (1040, 672)).save(path)


def encode(src, dest, out):
    from PIL import Image

    from examples.film.access import write
    from examples.film.encode import TEAL
    from examples.film.replay import H, W

    fit = json.loads((src / "vendor-fit.json").read_text())
    assert (
        not fit["unexpected"]
        and fit["step_verified_solids"] == 408
        and fit["thread_overlaps"] == 40
    )
    shots = [
        (
            0,
            "01    /    CUT & DRILL",
            "Four rails",
            [
                "2 × 27 in cross rails",
                "2 × 25 in side rails",
                "6061-T6 aluminum",
                "10 holes per rail",
                "Drill both walls",
            ],
            "27 × 27 in outside the frame   /   20 in between steering axes",
        ),
        (
            3.2,
            "02    /    MACHINE",
            "Corner plates",
            [
                "4 identical gussets",
                "1/8 in aluminum",
                "5 × 5 in footprint",
                "10 clearance holes",
                "1/2 in inside radius",
            ],
            "The drilled frame and gussets come from the same CAD model as the DXFs.",
        ),
        (
            5,
            "03    /    INSTALL",
            "Four WCP X2s",
            [
                "WCP-1701 geometry",
                "2 Kraken X60s per corner",
                "1 CANcoder per corner",
                "X1 gearing   /   12T drive",
                "4 in molded wheels",
            ],
            "WCP supplied the module CAD. Outpace simplified the motor interiors.",
        ),
        (
            9.4,
            "04    /    CHECK FIT",
            "40 mount screws",
            [
                "10 per module",
                "No. 10-32 × 2.5 in",
                "Kit hardware",
                "6.35 mm tapped plate",
                "3.175 mm tip projection",
            ],
            "The module mounts below the tubes. The gusset sits on the opposite face.",
        ),
        (
            12.45,
            "05    /    REOPEN STEP",
            "408 solid bodies",
            [
                "48 frame and screw bodies",
                "360 imported module bodies",
                "40 thread pairs aligned",
                "0 unexpected overlaps",
                "at the frame interfaces",
            ],
            "Mechanical design review   /   Wiring, bumpers and physical testing remain.",
        ),
    ]

    def frame(i):
        _, label, tag, lines, sub = next(v for v in reversed(shots) if i / 18 >= v[0])
        image = (
            Image.open(dest / f"frame-{i:03}.png")
            .convert("RGBA")
            .resize((W, H), Image.Resampling.LANCZOS)
        )
        return "WCP X2    /    Swerve drive", sub, label, tag, lines, TEAL, image

    write(out, 16, frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["mesh", "render", "encode"])
    parser.add_argument("src", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--device", default="CPU")
    parser.add_argument("--out", type=Path, default=Path("examples/milestones/10-swerve.mp4"))
    args = parser.parse_args()
    args.dest.mkdir(exist_ok=True, parents=True)
    if args.action == "mesh":
        mesh(args.dest)
    elif args.action == "render":
        render(args.src, args.dest, args.device)
    else:
        encode(args.src, args.dest, args.out)

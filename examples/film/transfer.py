"""Visualize recorded solver states, STEP stress and the rigid assembly sequence."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

from examples.film.encode import INK, TEAL, font, studio
from examples.film.replay import RED, H, W, paint, pipe
from mccad.sequence import smooth

BASE = Path(__file__).parents[1] / "topology" / "results"


def read(folder, key):
    with ZipFile(folder / f"{key}.zip") as z:
        data = {
            k: json.loads(z.read(k + ".json"))
            for k in ("load", "manifest", "plan", "plane", "fit", "evolution", "decision")
        }
        with np.load(io.BytesIO(z.read("field.npz")), allow_pickle=False) as arrays:
            data.update({k: arrays[k] for k in arrays.files})
    return data


def diagram(data, mode, frame=0):
    job = data["load"]["requirement"]
    width, height = job["width_mm"], job["height_mm"]
    px = 2 * min((W - 70) / width, (H - 72) / height)

    def at(x, y):
        return (round(W + (x - width / 2) * px), round(H + (height / 2 - y) * px))

    def point(p):
        return at(p["x_mm"], p["y_mm"])

    def dot(p, r, color, stroke=None):
        x, y = point(p)
        dr = r * px
        d.ellipse((x - dr, y - dr, x + dr, y + dr), fill=color, outline=stroke, width=4)

    pic = Image.new("RGBA", (W * 2, H * 2))
    d = ImageDraw.Draw(pic)
    left, top = at(0, height)
    right, bottom = at(width, 0)
    if mode == "density":
        e = data["evolution"]
        record = e["snapshots"][frame]
        field = np.frombuffer(bytes.fromhex(record["density_u8"]), np.uint8).reshape(
            e["ny"], e["nx"]
        )[::-1]
        color = (
            np.array([236, 243, 246])
            + (np.array([12, 102, 115]) - np.array([236, 243, 246])) * field[:, :, None] / 255
        )
        heat = Image.fromarray(color.astype(np.uint8)).resize(
            (right - left, bottom - top), Image.Resampling.NEAREST
        )
        pic.paste(heat, (left, top))
        d.text(
            (right - 3, bottom + 33),
            f"Iteration {record['iteration']:02} / 32",
            fill=INK,
            font=font(29, True),
            anchor="rm",
        )
    if mode == "stress":
        triangles = data["triangles"]
        values = data["vm_mpa_0"]
        palette = np.array(
            [[37, 59, 104], [13, 133, 147], [65, 189, 169], [243, 203, 102], [220, 75, 55]]
        )
        lut = np.array(
            [np.interp(np.linspace(0, 4, 256), np.arange(5), channel) for channel in palette.T],
            dtype=int,
        ).T
        coords = [at(*xy) for xy in data["xy"]]
        for row, idx in zip(triangles, np.clip(255 * values / 14, 0, 255).astype(int), strict=True):
            d.polygon([coords[n] for n in row], fill=tuple(lut[idx]))
        for i, color in enumerate(lut):
            x = W - 384 + 3 * i
            d.line((x, H * 2 - 42, x, H * 2 - 19), fill=tuple(color), width=4)
        for x, label in [(W - 409, "0"), (W + 409, "14 MPa")]:
            d.text(
                (x, H * 2 - 30),
                label,
                font=font(30, True),
                fill=INK,
                anchor="rm" if label == "0" else "lm",
            )
    if mode in ("wire", "solid"):
        for k, op in data["plan"]["model"]["features"].items():
            if op["op"] != "extrude":
                continue
            coords = [at(*p) for p in op["profile"]]
            if mode == "wire":
                d.line([*coords, coords[0]], fill=INK, width=4)
            else:
                d.polygon(coords, fill=TEAL if k == "profile_0" else (0, 0, 0, 0))
    if mode in ("density", "start"):
        d.rectangle((left, top, right, bottom), outline="#8ca9b7", width=3)
    for p in job["keepouts"]:
        dot(p, p["radius_mm"] + job["clearance_mm"], None, "#bc7b29")
        dot(p, p["radius_mm"], "#f8deaf")
        d.text(point(p), "Keep clear", fill="#805118", font=font(36, True), anchor="mm")
    if mode != "stress":
        for p in job["anchors"]:
            dot(p, 5, INK)
            dot(p, 2.25, "white")
        for p in job["loads"]:
            dot(p, 5, RED)
            dot(p, 2.25, "white")
            x, y = point(p)
            dx = p["fx_n"]
            dy = -p["fy_n"]
            n = np.hypot(dx, dy)
            a, b = dx / n, dy / n

            def tick(f, s, x=x, y=y, a=a, b=b):
                return (round(x + f * a - b * s), round(y + f * b + a * s))

            d.line([tick(48, 0), tick(166, 0)], fill=RED, width=10)
            d.polygon([tick(190, 0), tick(150, 20), tick(150, -20)], fill=RED)
    return pic.resize((W, H), Image.Resampling.LANCZOS)


def render(root, folder, output):
    def image(name):
        return (
            Image.open(root / f"{name}.png")
            .convert("RGBA")
            .resize((W, H), Image.Resampling.LANCZOS)
        )

    first, chosen, lab = [read(folder, name) for name in ("robot", "precision", "lab")]
    brief = chosen["load"]["requirement"]
    a = first["plane"]["fine"]["cases"][0]
    c = chosen["plane"]["fine"]["cases"][0]
    trials = chosen["decision"]["attempts"]
    motions = [
        next(v["actual"] for v in t["verification"] if v["metric"] == "load_0.motion_mm")
        for t in trials
    ]
    masses = [
        next(v["actual"] for v in t["verification"] if v["metric"] == "solid_mass_g")
        for t in trials
    ]
    cases = lab["plane"]["fine"]["cases"]
    heat = [diagram(chosen, "density", i) for i in range(len(chosen["evolution"]["snapshots"]))]
    frames = {
        "start": diagram(first, "start"),
        "wire": diagram(chosen, "wire"),
        "stress": diagram(chosen, "stress"),
        "robot": image("robot"),
        "precision": image("precision"),
        "lab": image("lab"),
        "fixture": diagram(lab, "solid"),
    }
    slides = [
        (
            2.7,
            "start",
            "ROBOT    /    REQUIREMENT",
            "Carry 100 N",
            [
                "Two fixed holes on the left.",
                "One downward force on the right.",
                "Keep the 46 mm circle clear.",
                "Leave 3 mm around it.",
            ],
            "The brief gives locations and loads. It contains no part outline.",
        ),
        (
            2.7,
            "robot",
            "FIRST PASS",
            "Lightest option",
            [
                f"{masses[0]:.2f} g including hardware",
                f"{a['motion_mm']:.4f} mm movement",
                "Initial limit    0.080 mm",
                "Pass",
            ],
            "Outpace chose a 3.175 mm aluminum sheet and three M4 screws.",
        ),
        (
            3.4,
            "robot",
            "REVISED REQUIREMENT",
            "Too flexible",
            [
                "New limit    0.020 mm",
                f"{masses[0]:.2f} g      {motions[0]:.6f} mm",
                f"{masses[1]:.2f} g      {motions[1]:.6f} mm",
                "Both exceed the numerical limit.",
            ],
            "The second result is borderline. A physical margin still matters.",
        ),
        (
            3.6,
            "density",
            "MATERIAL SEARCH",
            "Find load paths",
            [
                "Stiffness drives the search.",
                "Dark cells retain material.",
                "Light cells lose material.",
                "Mounting pads stay solid.",
            ],
            "Actual iterations for the selected 42% material target.",
        ),
        (
            2.7,
            "wire",
            "FROM GRID TO CAD",
            "Cut the outline",
            [
                "Smooth the boundary.",
                "Keep connected material.",
                "Extrude the sheet.",
                "Cut windows and drill holes.",
            ],
            "The outline and three windows come from the generated profile.",
        ),
        (
            3.6,
            "stress",
            "STEP REPLAY",
            "Check the revision",
            [
                f"{chosen['plane']['fine']['triangles']:,} triangles",
                f"{c['motion_mm']:.5f} mm movement",
                f"{brief['max_motion_mm']:.3f} mm limit",
                f"{c['peak_mpa']:.2f} MPa sampled peak",
                "Pass on both meshes",
            ],
            "Von Mises stress from the STEP model under the 100 N load.",
        ),
        (
            2.6,
            "fixture",
            "LAB FIXTURE    /    NEW INPUT",
            "Change the loads",
            [
                "Two fixed holes below.",
                "Two separate load cases above.",
                "One reserved space.",
                "The same solver runs again.",
            ],
            "The lab and robot briefs use the same material search.",
        ),
        (
            2.9,
            "lab",
            "LAB FIXTURE    /    RESULT",
            "Four interfaces",
            [
                f"{lab['manifest']['mass_g']:.2f} g including hardware",
                f"Case 1     {cases[0]['motion_mm']:.5f} mm",
                f"Case 2     {cases[1]['motion_mm']:.5f} mm",
                "Both meet the movement limit.",
            ],
            "The new boundary conditions produced a different support structure.",
        ),
        (
            1.7,
            "plate",
            "ROBOT    /    ASSEMBLY",
            "Place the plate",
            [
                "6061-T6 aluminum",
                "3.175 mm sheet",
                "Three mounting holes",
                "Three internal windows",
            ],
            "Assembly starts from the exported plate geometry.",
        ),
        (
            1.4,
            "washers",
            "ROBOT    /    ASSEMBLY",
            "Seat the washers",
            ["Three M4 washers", "8 mm outside diameter"],
            "Each mounting point has a flat seating surface.",
        ),
        (
            2.9,
            "screws",
            "ROBOT    /    ASSEMBLY",
            "Install the screws",
            [
                "Three M4 × 10 mm screws",
                "5.825 mm nominal engagement",
                "External tapped faces assumed.",
            ],
            "Insertion and rotation are illustrative. Threads are simplified.",
        ),
        (
            3.2,
            "precision",
            "VERIFIED CAD    /    EXPORT",
            "Finished bracket",
            [
                f"{chosen['manifest']['mass_g']:.2f} g installed",
                f"{chosen['fit']['clearances_mm'][0]:.2f} mm obstacle clearance",
                "7 solids, 0 interferences",
                "STEP, DXF, parts list and",
                "replayable load cases",
            ],
            "This is a digital design study. Physical qualification remains open.",
        ),
    ]
    fps = 20
    total = sum(round(duration * fps) for duration, *_ in slides)
    bg = studio(1280, 720)
    prev = Image.new("RGBA", (W, H))
    k = 0
    with pipe(output, fps) as process:
        for idx, (duration, key, section, tag, lines, caption) in enumerate(slides):
            n = round(duration * fps)
            for i in range(n):
                if key == "density":
                    pic = heat[round((len(heat) - 1) * i / (n - 1))]
                elif key in ("plate", "washers", "screws"):
                    frame = {"plate": 0, "washers": 34, "screws": 62}[key] + i
                    pic = image(f"assembly-{frame:03}")
                else:
                    pic = frames[key]
                if i < 7 and key not in ("washers", "screws"):
                    pic = Image.blend(prev, pic, smooth(i / 7))
                result = paint(
                    bg,
                    "Load paths    /    Generated plate geometry",
                    caption,
                    f"{idx + 1:02}    {section}",
                    tag,
                    lines,
                    RED if idx == 2 else TEAL,
                    pic,
                    (k + 1) / total,
                )
                process.stdin.write(result.tobytes())
                k += 1
            prev = pic
        process.stdin.close()
        if process.wait():
            raise RuntimeError("video encoding failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--results", type=Path, default=BASE)
    args = p.parse_args()
    render(args.root, args.results, args.output)

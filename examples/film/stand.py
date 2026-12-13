"""A display stand design review, generated from reimported CAD, fit evidence and search data."""

import argparse
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.render import FINISH, SCALE, configure
from examples.film.replay import RED, H, W, draw_edges, obj, paint, pipe, still, view
from mccad.sequence import smooth

DATA = Path(__file__).parents[1] / "stand" / "results"
WOODS = {
    "panel": ("dfb780", "f9e2bd"),
    "round": ("b78854", "ead4b3"),
    "winner": ("563124", "ae7046"),
}
BOARDS = ["left", "right", "deck"]
DISPLAY = ["foot", "post", "neck", "display", "glass"]
LAPTOP = ["laptop", "lid", "screen"]


def shader(item, key, grain=False):
    mat = item.data.materials[0]
    tree = mat.node_tree
    nodes, link = tree.nodes, tree.links.new
    bsdf = nodes.get("Principled BSDF")
    if key in WOODS:
        tex = nodes.new("ShaderNodeTexCoord")
        vec = nodes.new("ShaderNodeVectorMath")
        vec.operation = "MULTIPLY"
        vec.inputs[1].default_value = (1.5, 46, 9) if grain else (9, 2, 32)
        link(tex.outputs["Generated"], vec.inputs[0])
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 2.4
        noise.inputs["Detail"].default_value = 4
        noise.inputs["Roughness"].default_value = 0.62
        link(vec.outputs[0], noise.inputs["Vector"])
        ramp = nodes.new("ShaderNodeValToRGB")
        for stop, color in zip(ramp.color_ramp.elements, WOODS[key], strict=True):
            stop.color = tuple((n / 255) ** 2.2 for n in bytes.fromhex(color)) + (1,)
        link(noise.outputs[0], ramp.inputs[0])
        link(ramp.outputs[0], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 0.43
    if key in ("screen", "glass"):
        tex = nodes.new("ShaderNodeTexCoord")
        dot = nodes.new("ShaderNodeVectorMath")
        dot.operation = "DOT_PRODUCT"
        dot.inputs[1].default_value = (0.56, 0, 0.44)
        link(tex.outputs["Generated"], dot.inputs[0])
        ramp = nodes.new("ShaderNodeValToRGB")
        colors = (
            ["0b203e", "315e92", "20838a", "88c6ba"]
            if key == "glass"
            else ["251e41", "6b4670", "bc6d60", "eda76a"]
        )
        ramp.color_ramp.elements.new(0.37)
        ramp.color_ramp.elements.new(0.68)
        for stop, color in zip(ramp.color_ramp.elements, colors, strict=True):
            stop.color = tuple((n / 255) ** 2.2 for n in bytes.fromhex(color)) + (1,)
        link(dot.outputs[1], ramp.inputs[0])
        link(ramp.outputs[0], bsdf.inputs["Base Color"])
        link(ramp.outputs[0], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 0.55


def render(root, device):
    scene = configure(1024, 8, device)
    scene.render.resolution_y = 662
    FINISH.update({k: ("bdc9d4", 0.73, 0.32) for k in ["foot", "post", "neck", "laptop"]})
    FINISH.update({k: ("192433", 0.2, 0.4) for k in ("display", "lid")})
    FINISH.update({k: ("925123", 0.02, 0.4) for k in WOODS})

    def group(key, names, center):
        items = []
        for k in names:
            style = ("winner" if key == "low" else key) if k in BOARDS else k
            item = obj(scene, root / f"{key}-{k}.stl", key + "_" + k, style, center)
            shader(item, style, k == "deck")
            items.append(item)
        return items

    def shot(key, items):
        file = root / f"{key}.png"
        if not file.is_file():
            still(scene, file, items)

    center = (330, 100, 82)
    project = view(scene, center, -37, 21, 758)
    outlines = json.loads((root / "outlines.json").read_text())
    draw_edges([p for lines in outlines.values() for p in lines], project).save(root / "wires.png")
    for name in WOODS:
        items = group(name, BOARDS, center)
        shot(name, items)
    view(scene, (38, 40, 144), -125, -24, 170)
    detail = group("winner", BOARDS, (38, 40, 144))
    detail[2].location.z += 0.46
    shot("detail", detail)
    for name in ("low", "winner"):
        center = (330, 0, 326)
        full = group(name, BOARDS + DISPLAY + LAPTOP, center)
        view(scene, center, -90, 0, 1080)
        shot(name + "-front", full)
        center = (330, 0, 270)
        view(scene, center, -90, 0, 470)
        shot(name + "-gap", group(name, BOARDS + DISPLAY + LAPTOP, center))
    center = (330, -48, 300)
    view(scene, center, -52, 14, 1235)
    desk = group("winner", BOARDS + DISPLAY + LAPTOP, center)
    shot("complete", desk)
    center = (330, 100, 97)
    project = view(scene, center, -37, 21, 758)
    items = group("winner", BOARDS, center)
    for i in range(73):
        t = i / 18
        for j, k in enumerate(("left", "right", "deck")):
            if k == "deck":
                items[j].location.z = (-97 + 330 * (1 - smooth((t - 2) / 1.8))) * SCALE
            else:
                offset = (-680 if j == 0 else 680) * (1 - smooth((t - j * 0.95) / 1.05))
                items[j].location.x = (-330 + offset) * SCALE
        count = 1 + (t >= 0.95) + (t >= 2.0)
        shot(f"build-{i}", items[:count])
    for i in range(55):
        t = i / 18
        view(scene, (330, -48, 300), -52 - 10 * smooth(t / 3), 14 - 7 * smooth(t / 3), 1235)
        for item in desk[3:8]:
            item.location.z = (-300 + 790 * (1 - smooth(t / 1.5))) * SCALE
        for item in desk[8:]:
            item.location.y = (48 - 880 * (1 - smooth((t - 1.45) / 1.4))) * SCALE
        shot(f"desk-{i}", desk if t >= 1.45 else desk[:8])


def movie(root, output, results=DATA):
    data = json.loads((results / "comparison.json").read_text())
    winner = data["exports"]["winner"]
    fit = winner["fit"]
    screen = data["screen"]
    fps = 18
    bg = studio(1280, 720)
    slides = [
        (
            2.5,
            "low-front",
            "DESIGN BRIEF",
            "See both screens",
            [
                "27-inch Studio Display",
                "16-inch MacBook Pro",
                "Target    15 mm clear gap",
                "Load     6.3 kg",
            ],
            "Raise the upright monitor just above the open laptop.",
        ),
        (
            3.1,
            "low-gap",
            "REJECTED    /    140 MM",
            "Too low",
            [
                f"{abs(data['rejected']['nominal_gap_mm']):.1f} mm housing overlap",
                "in the front view.",
                "The devices are separated",
                "front to back.",
            ],
            "Red marks the projected overlap of the two housings.",
        ),
        (
            2.9,
            "wires",
            "DESIGN SEARCH",
            "Compare options",
            [
                f"{screen['evaluated']:,} combinations",
                f"{screen['screen_passed']} passed the screen",
                "3 woods × 3 support shapes",
                "4 widths and 4 depths",
                "4 thicknesses and 19 lifts",
            ],
            "Rank by lowest lift, then mass, then predicted sag.",
        ),
    ]
    for key, letter, title, wood, caption in [
        (
            "panel",
            "A",
            "Solid ends",
            "Hard maple",
            "The simplest cut pattern and the stiffest deck of these three.",
        ),
        (
            "round",
            "B",
            "Round windows",
            "White ash",
            "A 96 mm diameter opening removes material from each support.",
        ),
        (
            "winner",
            "C",
            "Bridge ends",
            "Black walnut",
            "The lightest passing choice at the lowest acceptable lift.",
        ),
    ]:
        row = data["exports"][key]
        with ZipFile(results / f"{key}.zip") as archive:
            load = json.loads(archive.read("load.json"))
        slides.append(
            (
                2.8,
                key,
                "OPTION   " + letter + "    /    " + wood.upper(),
                title,
                [
                    f"{load['density_kg_m3']} kg/m³    ·    {load['longitudinal_mpa'] / 1000:.2f} GPa",
                    f"{row['mass_g'] / 1000:.2f} kg    stand mass",
                    f"{row['fit']['sag_mm']:.3f} mm    deck sag",
                    "660 × 200 × 170 mm",
                    "19 mm boards",
                ],
                caption,
            )
        )
    slides.extend(
        [
            (
                2.8,
                "detail",
                "JOINT DETAIL",
                "Seat each end",
                [
                    "Deck underside, enlarged",
                    "19.2 mm wide groove",
                    "4 mm deep",
                    "0.1 mm nominal gap per side",
                ],
                "Two grooves locate the supports. The bond still requires testing.",
            ),
            (
                4.1,
                "build",
                "ASSEMBLY",
                "Join three boards",
                [
                    "2 matching supports",
                    "1 grooved deck",
                    "Both seats checked",
                    "0 solid interferences",
                ],
                "The model uses two part definitions and three placed solids.",
            ),
            (
                3.1,
                "desk",
                "FIT STUDY",
                "Place the devices",
                [
                    "Monitor centered on deck",
                    "Laptop 50 mm in front",
                    "Devices shown as simplified",
                    "dimensioned envelopes.",
                ],
                "The display rests on its original pedestal.",
            ),
            (
                3.5,
                "winner-gap",
                "CHECK    /    170 MM",
                "Clearance passes",
                [
                    f"{fit['nominal_gap_mm']:.1f} mm    nominal gap",
                    "− 5.0 mm    size allowance",
                    f"− {fit['sag_mm']:.3f} mm    predicted sag",
                    f"= {fit['loaded_gap_mm']:.2f} mm    remaining",
                    "15 mm minimum",
                ],
                "The assumed 116 mm housing offset needs a physical measurement.",
            ),
            (
                3.4,
                "complete",
                "EXPORT    /    STEP",
                "Walnut bridge",
                [
                    "Stand assembly and parts",
                    "End and deck DXF files",
                    "Cut list and fit report",
                    "Separate equipment layout",
                ],
                "Digital fit verified for the assumptions shown. Hardware testing is still open.",
            ),
        ]
    )
    total = sum(round(row[0] * fps) for row in slides)

    def load(name):
        pic = (
            Image.open(root / f"{name}.png")
            .convert("RGBA")
            .resize((W, H), Image.Resampling.LANCZOS)
        )
        if name in ("low-gap", "winner-gap"):
            from PIL import ImageDraw

            draft = ImageDraw.Draw(pic, "RGBA")
            top = round(H / 2 + (270 - 264.9) * W / 470)
            edge = round(H / 2 + (270 - (256 if name == "low-gap" else 286)) * W / 470)
            color = RED if name == "low-gap" else TEAL
            for y in [top, edge]:
                draft.line((50, y, 770, y), fill=color, width=3)
            for x in [164, 656]:
                draft.line((x, top, x, edge), fill=color, width=4)
        return pic

    prev = Image.new("RGBA", (W, H))
    k = 0
    with pipe(output, fps) as process:
        for index, (seconds, key, section, tag, lines, caption) in enumerate(slides):
            n = round(seconds * fps)
            moving = key in ["build", "desk"]
            if not moving:
                target = load(key)
            for i in range(n):
                if moving:
                    target = load(f"{key}-{min(i, 72 if key == 'build' else 54)}")
                pic = Image.blend(prev, target, smooth(i / 7)) if i < 7 else target
                page = paint(
                    bg,
                    "Studio Display    /    Desktop riser",
                    caption,
                    f"{index + 1:02}    {section}",
                    tag,
                    lines,
                    RED if key == "low-gap" else TEAL,
                    pic,
                    (k + 1) / total,
                )
                process.stdin.write(page.tobytes())
                k += 1
            prev = target
        process.stdin.close()
        if process.wait():
            raise RuntimeError("encode failed")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--device", default="CPU")
    p.add_argument("--encode-only", action="store_true")
    p.add_argument("--results", type=Path, default=DATA)
    args = p.parse_args()
    if not args.encode_only:
        render(args.root, args.device)
    movie(args.root, args.output, args.results)

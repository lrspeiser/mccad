"""Show the STEP assembly, full-frame comparison, and recorded transport traces."""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from .encode import INK, SLATE, TEAL, font, studio

W, H, FPS = 1280, 720, 15
AMBER = "#c57723"
FAULT = "#aa482d"
FUEL = ("#e3aa33", "#efd360", "#bf8b52", "#ed9857")


def label(draw, xy, text, size, color=INK, bold=False):
    draw.text(xy, text, font=font(size, bold), fill=color, anchor="lm")


def cover(image, source, xy, max_size):
    picture = source.copy()
    picture.thumbnail(max_size)
    pivot = (xy[0] + (max_size[0] - picture.width) // 2, xy[1])
    image.paste(picture, pivot, picture.getchannel("A") if picture.mode == "RGBA" else None)


def transport(draw, box, trace, state, heading):
    px, py = box
    sx, sy = 415, 307
    draw.rounded_rectangle((px, py, px + 540, py + 444), radius=17, fill="white", outline="#b7c9d0")
    label(draw, (px + 24, py + 27), heading, 24, bold=True)
    origin = (px + 267, py + 72)

    def xy(x, y):
        return (origin[0] + x * sx, origin[1] + (0.79 - y) * sy)

    # Draw the hopper proxy and outlet marks in the solver's world frame.
    a, b = xy(-0.367, 0.56), xy(0.367, -0.25)
    draw.rounded_rectangle((*a, *b), radius=12, fill="#e7f1f3", outline="#abc3cb", width=2)
    for x in [-0.210, 0.210] if trace["trial"]["design"] == "stock" else [0.210]:
        draw.line([xy(x - 0.07, -0.22), xy(x + 0.07, -0.22)], fill=TEAL, width=6)
    if trace["trial"]["design"] == "cassette":
        draw.line([xy(-0.278, -0.06), xy(0.1, -0.06)], fill="#527483", width=8)
    before = [f for f in trace["frames"] if f["time_s"] <= state["time_s"]][::5]
    for i, ball in enumerate(state["xyz_m"]):
        before_stop = [f for f in before if str(i) not in f["terminal"]]
        path = [xy(*f["xyz_m"][i][:2]) for f in before_stop]
        if len(path) > 1:
            draw.line(path, fill=FUEL[i], width=3)
        terminal = state["terminal"].get(str(i))
        if terminal:
            event = trace["final"][i]
            ball = event["xyz_m"]
        x, y = xy(*ball[:2])
        color = FAULT if terminal == "jam" else "#526571" if terminal == "lost" else "#a36c19"
        draw.ellipse((x - 20, y - 20, x + 20, y + 20), outline=color, fill=FUEL[i], width=3)
        if terminal:
            draw.text(
                (x, y),
                "×" if terminal == "jam" else "–",
                font=font(22, True),
                fill=color,
                anchor="mm",
            )
    if trace["worst_contact"] and state["time_s"] >= trace["worst_contact"]["time_s"]:
        x, y = xy(*trace["worst_contact"]["xyz_m"][:2])
        draw.ellipse((x - 11, y - 11, x + 11, y + 11), outline=FAULT, width=4)
    label(
        draw,
        (px + 24, py + 427),
        f"{state['time_s']:.2f} s  ·  seed {trace['trial']['seed']}",
        16,
        SLATE,
    )
    for i, event in enumerate(trace["final"]):
        if str(i) in state["terminal"]:
            label(
                draw,
                (px + 230 + i * 68, py + 427),
                event["event"],
                15,
                FAULT if event["event"] == "jam" else SLATE,
            )


def compose(stages, raw, evidence, output):
    bg = studio(W, H)
    reference = Image.open(evidence / "full-frame-comparison.png").convert("RGB")
    fidelity = json.loads((evidence / "full-frame-comparison.json").read_text())
    summary = json.loads((evidence / "transport-contact-summary.json").read_text())
    handoff = json.loads((evidence / "digital-handoff.json").read_text())
    matched = {
        row["trial"]["design"]: row
        for row in summary["trials"]
        if row["trial"]["seed"] == 971
        and row["trial"]["load"] == "crowded"
        and row["trial"]["scenario"] == "nominal"
    }
    traces = {
        name: json.loads((raw / row["case_sha256"] / "0.001-16" / "trace.json").read_text())
        for name, row in matched.items()
    }
    images = [Image.open(stages / f"{i:03d}.png").convert("RGBA") for i in range(36)]
    with subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ],
        stdin=subprocess.PIPE,
    ) as proc:
        for j in range(FPS * 23):
            s = j / FPS
            image = bg.copy()
            d = ImageDraw.Draw(image)
            label(d, (54, 45), "Outpace   /   Mixtape digital validation", 23, SLATE)
            if s < 7:
                k = min(35, round(s / 6.0 * 35))
                cover(image, images[k], (26, 76), (868, 565))
                label(d, (887, 218), "Cassette assembly", 28, bold=True)
                for index, text in enumerate(
                    (
                        "Actual CAD parts",
                        "26 verified STEP solids",
                        "Stock ramp retained",
                        "Prototype review",
                    )
                ):
                    label(d, (887, 280 + index * 47), text, 22, TEAL if index == 3 else SLATE)
                label(
                    d,
                    (55, 658),
                    "Mounting plates   /   rollers and drive   /   belt and support guide",
                    22,
                    bold=True,
                )
            elif s < 12:
                label(d, (54, 110), "Compare the complete silhouettes", 35, bold=True)
                cover(image, reference, (54, 154), (1172, 421))
                for i, (name, view) in enumerate(fidelity["views"].items()):
                    label(
                        d,
                        (90 + 402 * i, 609),
                        f"{name.title()}    {view['mask_iou']:.1%}",
                        27,
                        TEAL,
                        True,
                    )
                label(d, (55, 661), "Native Onshape views aligned with Outpace renders", 20, SLATE)
            elif s < 20:
                label(d, (54, 107), "Follow the simulated ball path", 35, bold=True)
                for i, (key, trace) in enumerate(traces.items()):
                    index = min(len(trace["frames"]) - 1, int((s - 12) * 21))
                    transport(
                        d,
                        (58 + 616 * i, 149),
                        trace,
                        trace["frames"][index],
                        "Stock two turrets" if key == "stock" else "Single turret + cassette",
                    )
                label(
                    d,
                    (60, 623),
                    "Top-down projection of 3D MuJoCo data  ·  uncalibrated contact proxies",
                    20,
                    SLATE,
                )
                label(
                    d,
                    (60, 656),
                    "Red ring marks the peak simulated penetration. × indicates a recorded jam.",
                    18,
                    FAULT,
                )
            else:
                label(d, (55, 127), "What the checks found", 43, bold=True)
                label(
                    d,
                    (55, 223),
                    f"{summary['all_checks_pass']} / {summary['cases']} cases stable under both refinements",
                    32,
                    TEAL,
                    True,
                )
                label(d, (55, 298), "No deliveries in the fine contact runs", 30, FAULT, True)
                margin = handoff["best"]["margin_with_allowance_mm"]
                label(
                    d,
                    (55, 373),
                    f"{margin:.2f} mm clearance after the assumed tolerance stack",
                    30,
                    FAULT,
                    True,
                )
                label(d, (55, 469), "Hardware qualification remains open", 28, SLATE)
            d.rectangle((55, 690, 1225, 694), fill="#bfced4")
            d.rectangle((55, 690, round(55 + 1170 * (j + 1) / (23 * FPS)), 694), fill=TEAL)
            proc.stdin.write(image.tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("FFmpeg could not encode the validation film")


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    for name in ("assembly_frames", "raw_contact", "evidence", "output"):
        options.add_argument(name, type=Path)
    args = options.parse_args()
    compose(args.assembly_frames, args.raw_contact, args.evidence, args.output)

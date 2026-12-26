"""Composite the transparent animation on a studio backdrop with progress titles and encode H.264."""

import argparse
import json
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

INK = "#123046"
TEAL = "#047782"
SLATE = "#456071"


@lru_cache
def font(size, bold=False):
    name = "/System/Library/Fonts/HelveticaNeue.ttc"
    if Path(name).exists():
        return ImageFont.truetype(name, size, index=1 if bold else 10)
    return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)


def studio(w, h):
    x, y = np.meshgrid(np.linspace(-1, 1, w), np.linspace(-1, 1, h))
    field = np.exp(-1.15 * x * x - 1.35 * (y + 0.28) ** 2)
    rgb = np.stack([219 + 32 * field, 229 + 24 * field, 235 + 19 * field], axis=-1)
    bg = Image.fromarray(rgb.astype(np.uint8))
    dots = ImageDraw.Draw(bg)
    step = max(12, w // 32)
    for row in range(step // 2, h, step):
        for col in range(step // 2, w, step):
            if h * 0.13 < row < h * 0.85:
                dots.point((col, row), "#b3c6cd")
    return bg


@lru_cache
def viewport(size):
    w, h = size
    y = np.linspace(0, 720, h)
    fade = np.interp(y, [66, 96, 595, 628], [0, 255, 255, 0])
    return Image.fromarray(fade.astype(np.uint8).reshape(h, 1)).resize((w, h))


def composite(bg, root, meta, index):
    w, _h = bg.size
    t = index / meta["fps"]
    s = w / 1280
    stages = meta["stages"]
    number = 1 + sum(x["start_s"] <= t for x in stages[1:])
    count = len(meta["tracks"])
    seated = sum(o["end_s"] <= t for o in meta["tracks"].values())
    done = seated == count
    label = "Assembly complete" if done else stages[number - 1]["title"]
    layer = bg.copy()
    with Image.open(root / f"{index:04d}.png") as model:
        if model.size != layer.size:
            raise ValueError("frame size mismatch")
        layer.paste(model, (0, 0), ImageChops.multiply(model.getchannel("A"), viewport(model.size)))
    d = ImageDraw.Draw(layer)

    def title(x, y, text, size, color, bold=False, anchor="lm"):
        d.text(
            (int(x * s), int(y * s)),
            text,
            font=font(round(size * s), bold),
            fill=color,
            anchor=anchor,
        )

    title(48, 49, "Outpace", 30, INK, True)
    d.line((174 * s, 34 * s, 174 * s, 64 * s), fill="#99aeb8", width=max(1, round(s)))
    title(196, 50, meta.get("title", "Dual-channel instrument"), 22, SLATE)
    title(1232, 49, f"{seated:02} / {count:02}   PARTS SEATED", 17, TEAL, True, "rm")
    caption = f"{number:02}" if not done else "END"
    title(49, 647, caption, 19, TEAL, True)
    title(109, 646, label, 33, INK, True)
    tag = f"{meta['mass_g']:.2f} g   /   Modeled mass" if done else "Assembly study   /   04"
    title(1231, 649, tag, 18, SLATE, False, "rm")
    for i, stage in enumerate(stages):
        x = 48 + 1184 * i / len(stages)
        width = 1184 / len(stages) - 5
        value = max(0, min(1, (t - stage["start_s"]) / (stage["end_s"] - stage["start_s"])))
        d.rectangle(
            (round(s * x), round(s * 684), round(s * (x + width)), round(s * 687)), fill="#b2c5ce"
        )
        if value > 0:
            d.rectangle(
                (round(s * x), round(s * 684), round(s * (x + width * value)), round(s * 687)),
                fill=TEAL,
            )
    return layer


def encode(root, path, previews=None):
    info = json.loads((root / "timeline.json").read_text())
    w = info["width"]
    h = w * 9 // 16
    fps = info["fps"]
    bg = studio(w, h)
    if previews:
        for i in previews:
            composite(bg, root, info, i).save(root / f"preview-{i}.png")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    n = round(info["duration_s"] * fps)
    command = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
        for i in range(n):
            proc.stdin.write(composite(bg, root, info, i).tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("encoder failed")
    checks = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames,width,height",
                "-of",
                "json",
                str(path),
            ]
        )
    )["streams"]
    if (
        len(checks) != 1
        or int(checks[0]["nb_read_frames"]) != n
        or (checks[0]["width"], checks[0]["height"]) != (w, h)
    ):
        raise ValueError("incomplete film")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--preview", type=int, nargs="*")
    args = p.parse_args()
    encode(args.directory, args.output, args.preview)

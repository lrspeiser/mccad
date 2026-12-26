"""Film the exact fixture models from the packaged offline qualification."""

import argparse
import json
from pathlib import Path

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.first_part import verified
from examples.film.project_transfer import solid
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def movie(workspace, output, product=None):
    trace = json.loads((workspace / "trace.json").read_text())
    if trace["repair"]["revision"] != trace["final"]["revision"]:
        raise ValueError("The committed CAD must match the preview after restart")
    cache = workspace / "mac-pilot-stills"
    cache.mkdir(parents=True, exist_ok=True)
    FINISH.update(
        {"transfer-front": ("39789d", 0.30, 0.32), "transfer-rear": ("ba703e", 0.30, 0.31)}
    )
    source = workspace / "source"
    repaired = solid(source, trace["final"], cache, "final")
    stages = (
        (
            0,
            "Start from scratch",
            ("Two sensor plates", "12 mm minimum service gap"),
            Image.new("RGBA", (W, H)),
            TEAL,
        ),
        (
            4,
            "Build and save both plates",
            ("48 mm plate width", "Save the editable Outpace project"),
            solid(source, trace["initial"], cache, "initial"),
            TEAL,
        ),
        (
            8,
            "Catch an interference",
            ("80 mm plate width", "The preview is blocked"),
            solid(source, trace["clash"], cache, "clash"),
            RED,
        ),
        (
            12,
            "Recover the CAD edit",
            (
                "60 mm plate width",
                "Restart the engine with network blocked",
                "Apply the same 60 mm preview",
            ),
            repaired,
            TEAL,
        ),
        (
            17,
            "Verify the repaired STEP",
            (
                f"{trace['current_step']['solids']} valid solids",
                f"{trace['current_step']['gap_mm']:g} mm measured service gap",
            ),
            repaired,
            TEAL,
        ),
        (
            21,
            "Reopen the saved project",
            (
                "Reopen its original revision offline",
                f"{trace['restored_step']['gap_mm']:g} mm original STEP clearance",
            ),
            solid(workspace / "restored", trace["restored"], cache, "restored"),
            TEAL,
        ),
    )
    seconds = 26
    if product:
        from examples.film.thermal_bench import render

        packaged = json.loads((product / "product-checks.json").read_text())
        if packaged["version"] != trace["builds"]["current"]:
            raise ValueError("The product checks belong to a different app version")
        thermal = packaged["thermal"]
        result = verified(product / "offline", thermal["artifact"], "thermal-result.json")
        field = json.loads(result.read_text())["view"]
        stages += (
            (
                26,
                "Run the bundled solver",
                (
                    f"{thermal['peak_c']:.2f} °C peak, {thermal['limit_c']:.0f} °C limit",
                    "Field calculated by the Mac package",
                ),
                render(
                    product / "offline",
                    thermal["artifact"],
                    cache,
                    "packaged-thermal",
                    field,
                ),
                TEAL,
            ),
        )
        seconds = 31
    bg, fps = studio(1280, 720), 15
    with pipe(output, fps) as encoder:
        for frame in range(seconds * fps):
            time = frame / fps
            index, (_, title, lines, visual, accent) = next(
                (i, stage) for i, stage in reversed(tuple(enumerate(stages))) if time >= stage[0]
            )
            page = paint(
                bg,
                f"Mac pilot {trace['builds']['current']}",
                "Packaged offline CAD",
                f"{index + 1} / {len(stages)}",
                title,
                lines,
                accent,
                visual,
                time / seconds,
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--product", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output, args.product)

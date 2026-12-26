"""Register and compare Onshape print crops with orthographic Outpace renders."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import affine_transform
from scipy.optimize import differential_evolution

from mccad.packages import save, sha


def alpha(path):
    im = Image.open(path).convert("RGBA")
    mask = np.asarray(im.getchannel("A").resize((360, 280))) > 100
    return mask


def register(native, cad):
    raw_y, raw_x = np.where(native)
    clipped = bool(
        min(
            raw_x.min(),
            raw_y.min(),
            native.shape[1] - 1 - raw_x.max(),
            native.shape[0] - 1 - raw_y.max(),
        )
        <= 1
    )

    def transformed(params, order=0):
        scale, row, col = params
        middle = np.array(native.shape) / 2
        off = np.array(cad.shape) / 2 - (middle + np.array([row, col])) / scale
        return (
            affine_transform(
                cad.astype(np.uint8),
                np.eye(2) / scale,
                offset=off,
                order=order,
                output_shape=native.shape,
            )
            > 0
        )

    def cost(params):
        compared = transformed(params)
        return 1 - (compared & native).sum() / max((compared | native).sum(), 1)

    # One uniform pixel scale after resampling the CAD to the reference aspect.
    optimum = differential_evolution(
        cost, [(0.6, 3.5), (-70, 70), (-80, 80)], seed=341, popsize=8, maxiter=25
    )
    return transformed(optimum.x), {
        "sampled_pixels": int(native.size),
        "intersection_over_union_visible_crop": 1 - float(optimum.fun),
        "native_foreground_fraction": float(native.mean()),
        "cropped_at_image_border": clipped,
        "registered_scale_and_offsets": optimum.x.tolist(),
    }


def panel(root, cad_root, dest):
    pic = Image.new("RGB", (1120, 770), "#eff6f7")
    pen = ImageDraw.Draw(pic)
    pen.text((16, 19), "Mixtape orthographic CAD comparison", fill="#143845")
    pen.text(
        (16, 43), "Teal agreement  /  Orange Onshape only  /  Indigo Outpace only", fill="#395762"
    )
    results = {}
    for i, direction in enumerate(("front", "right", "top")):
        source = root / f"native-{direction}-mask.png"
        cad_path = cad_root / (direction + ".png")
        im = Image.open(cad_path).convert("RGBA")
        if direction == "top":
            # The Blender up vector at zenith points opposite the Onshape Y axis.
            im = im.transpose(Image.Transpose.ROTATE_180)
        native = alpha(source)
        # Preserve physical pixel aspect in each intermediate canvas.
        native_ratio = Image.open(source).width / Image.open(source).height
        rendered_ratio = im.width / im.height
        color = im.getchannel("A")
        if rendered_ratio > native_ratio:
            new_height = round(im.width / native_ratio)
            padded = Image.new("L", (im.width, new_height))
            padded.paste(color, (0, (new_height - im.height) // 2))
        else:
            new_width = round(im.height * native_ratio)
            padded = Image.new("L", (new_width, im.height))
            padded.paste(color, ((new_width - im.width) // 2, 0))
        cad = np.asarray(padded.resize((360, 280))) > 100
        comparison, stats = register(native, cad)
        results[direction] = stats | {
            "onshape_sha256": sha(source),
            "mccad_sha256": sha(cad_path),
            "cad_raster_rotation_deg": 180 if direction == "top" else 0,
        }
        overlay = np.full((*comparison.shape, 3), [232, 242, 243], dtype=np.uint8)
        overlay[comparison & native] = [49, 127, 129]
        overlay[native & ~comparison] = [225, 125, 64]
        overlay[comparison & ~native] = [102, 95, 163]
        x = 10 + i * 370
        ref = Image.open(source).convert("RGBA")
        ref.thumbnail((350, 275), Image.Resampling.LANCZOS)
        pic.paste(ref, (x, 88), ref)
        pic.paste(Image.fromarray(overlay), (x, 424))
        pen.text((x + 2, 66), direction.title() + "  /  Onshape", fill="#143845")
        pen.text(
            (x + 2, 396),
            f"Visible mask overlap {stats['intersection_over_union_visible_crop']:.1%}",
            fill="#143845",
        )
    pen.text(
        (16, 730),
        "Scale and translation registered independently. Native print margins crop some geometry.",
        fill="#395762",
    )
    pic.save(dest / "native-mask-comparison.png")
    save(
        dest,
        "native-mask-comparison.json",
        {
            "views": results,
            "scope": "Visible crop only. Onshape PNG export clipped some silhouette extent. No full-frame fidelity claim.",
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("rendered", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    panel(args.source, args.rendered, args.output)

"""Compare uncropped native CAD silhouettes against Outpace orthographic renders."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy.ndimage import binary_dilation, generate_binary_structure, label

from examples.qualification_native_views import register
from mccad.packages import save, sha

ROI = (290, 87, 1114, 587)
VIEWS = ("front", "right", "top")
MASK_SIZE = (360, 280)


def native_mask(path):
    image = Image.open(path).convert("RGB")
    if image.size != (1280, 720):
        raise ValueError("expected the documented Onshape viewer viewport")
    crop = image.crop(ROI)
    pixels = np.asarray(crop.resize(MASK_SIZE, Image.Resampling.LANCZOS))
    mask = pixels.min(axis=2) < 232
    labels, _ = label(mask)
    count = np.bincount(labels.ravel())
    return crop, mask & (count[labels] >= 5)


def cad_mask(path, direction):
    image = Image.open(path).convert("RGBA")
    if direction == "top":
        # Explicitly align positive Y up with the native view cube.
        image = image.transpose(Image.Transpose.ROTATE_180)
    alpha = image.getchannel("A")
    ratio = (ROI[2] - ROI[0]) / (ROI[3] - ROI[1])
    extent = max(alpha.width, round(alpha.height * ratio))
    frame = ImageOps.pad(alpha, (extent, round(extent / ratio)), color=0)
    return np.asarray(frame.resize(MASK_SIZE, Image.Resampling.LANCZOS)) > 100


def margin(mask):
    iy, ix = np.where(mask)
    if not len(iy):
        raise ValueError("empty silhouette")
    return int(min(ix.min(), iy.min(), mask.shape[1] - 1 - ix.max(), mask.shape[0] - 1 - iy.max()))


def compare(native, cad, output):
    panel = Image.new("RGB", (1136, 714), "#eef5f7")
    draw = ImageDraw.Draw(panel)
    draw.text((16, 18), "Mixtape full-frame silhouette check", fill="#143845")
    draw.text(
        (16, 39), "Orange native only   /   Indigo Outpace only   /   Teal agreement", fill="#324556"
    )
    views = {}
    for i, direction in enumerate(VIEWS):
        source = native / f"onshape-{direction}.jpg"
        render = cad / (direction + ".png")
        picture, baseline = native_mask(source)
        aligned, initial = register(baseline, cad_mask(render, direction))
        baseline_margin = margin(baseline)
        version_margin = margin(aligned)
        if min(baseline_margin, version_margin) < 2:
            raise ValueError(f"{direction} silhouette is clipped")
        raw_iou = (baseline & aligned).sum() / (baseline | aligned).sum()
        neighborhood = generate_binary_structure(2, 2)
        inside = (baseline & binary_dilation(aligned, neighborhood, iterations=2)).sum()
        reciprocal = (aligned & binary_dilation(baseline, neighborhood, iterations=2)).sum()
        agreement = min(inside / baseline.sum(), reciprocal / aligned.sum())
        views[direction] = {
            "native_capture_sha256": sha(source),
            "mccad_render_sha256": sha(render),
            "native_margin_px": baseline_margin,
            "mccad_margin_px": version_margin,
            "mask_iou": float(raw_iou),
            "two_pixel_boundary_agreement": float(agreement),
            "scale_and_offsets": initial["registered_scale_and_offsets"],
        }
        overlay = np.full((*aligned.shape, 3), [224, 239, 241], dtype=np.uint8)
        overlay[aligned & baseline] = [49, 127, 129]
        overlay[baseline & ~aligned] = [225, 125, 64]
        overlay[aligned & ~baseline] = [102, 95, 163]
        x = 12 + i * 373
        picture.thumbnail((360, 250), Image.Resampling.LANCZOS)
        panel.paste(picture, (x, 92))
        panel.paste(Image.fromarray(overlay), (x, 360))
        draw.text((x, 72), direction.title() + " / Onshape", fill="#143845")
        draw.text((x, 337), f"Raw overlap  {raw_iou:.1%}", fill="#143845")
    draw.text(
        (14, 690),
        "Full foregrounds fit inside the comparison frame. Registration applies translation and uniform scaling only.",
        fill="#324556",
    )
    panel.save(output / "full-frame-comparison.png")
    result = {
        "method": "Orthographic native Onshape viewport against the same installed STEP poses. White background and alpha masks registered with uniform scale and translation. Full silhouettes fit within each mask frame.",
        "scope": "Display fidelity of this three-view source pose. Other joint positions, finishes and part identity require separate checks.",
        "views": views,
    }
    save(output, "full-frame-comparison.json", result)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("native", type=Path)
    cli.add_argument("cad", type=Path)
    cli.add_argument("output", type=Path)
    opt = cli.parse_args()
    result = compare(opt.native, opt.cad, opt.output)
    print({k: v["mask_iou"] for k, v in result["views"].items()})

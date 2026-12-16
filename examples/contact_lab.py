"""End-to-end optical and mechanical checks using synthetic laboratory inputs."""

import argparse
import asyncio
import json
import os
from pathlib import Path

import numpy as np

from examples.project_transfer import workspace
from examples.reefscape_report import read
from examples.video_carriage import register


def mechanical():
    return {
        "motor_rpm": 1800,
        "motor_nm": 0.25,
        "efficiency": 0.83,
        "ratios": [4, 6, 8, 10],
        "target_rpm": 300,
        "required_nm": 0.35,
        "radial_load_n": 75,
        "max_deflection_mm": 0.16,
        "min_factor": 2,
        "arm_lengths_mm": [20, 30, 40, 55],
        "arm_width_mm": 20,
        "arm_thickness_mm": 6,
        "tip_force_n": 9,
        "min_reach_mm": 30,
        "spans_mm": [55, 75, 100],
        "bearings": [
            {
                "name": f"ring-{d}",
                "bore_mm": d,
                "outside_mm": d + 12,
                "width_mm": 6,
                "radial_n": 200,
            }
            for d in [6, 8, 10]
        ],
        "stock": [
            {"name": "light", "density_kg_m3": 2700, "yield_mpa": 240, "modulus_gpa": 69},
            {"name": "heavy", "density_kg_m3": 7800, "yield_mpa": 320, "modulus_gpa": 200},
        ],
    }


def material():
    return {
        "diameter_mm": 100,
        "mass_kg": 0.1,
        "force_curve": [[x, 22 * (x / 10) ** 1.45] for x in [2, 4, 6, 8, 10, 12, 15]],
        "rebounds": [[40, 11], [50, 14]],
        "pulls": [[1, 0.35], [2, 0.70]],
        "rolling_pulls": [[1, 0.02]],
        "provenance": "synthetic",
    }


def generate(folder):
    import cv2 as cv

    from mccad.video_frames import writer

    folder.mkdir(parents=True, exist_ok=True)
    t = np.arange(120) / 119
    truth = np.column_stack(
        [190 * t - 95, -60 * np.sin(t * 2 * np.pi), 690 - 110 * np.cos(t * 2 * np.pi)]
    )
    cameras = []
    for j, (cx, cy) in enumerate([(-130, 0), (130, 0), (0, -98)]):
        p = np.array([[600, 0, 320, -600 * cx], [0, 600, 180, -600 * cy], [0, 0, 1, 0]], float)
        cameras.append(p.tolist())
        with writer(folder / f"sensor-{j}.mp4", 640, 360, 20) as stream:
            for i, world in enumerate(truth):
                im = np.full((360, 640, 3), 242, np.uint8)
                u, v, z = p @ np.r_[world, 1.0]
                if not ((j == 0 and 24 <= i < 40) or (j < 2 and 65 <= i < 71)):
                    cv.circle(im, (round(u / z), round(v / z)), 13, (0, 195, 0), -1, cv.LINE_AA)
                stream.write(im.tobytes())
    return cameras, truth


async def run(work, folder, exe=None):
    mats, truth = generate(folder)
    async with workspace(
        work, exe, env=None if exe else {"PYTHONPATH": os.getenv("PYTHONPATH", "")}
    ) as call:
        views = []
        for j, matrix in enumerate(mats):
            clip = await register(call, folder / f"sensor-{j}.mp4", "video")
            track = await call(
                "video_track",
                {"clip": clip, "fps": 20, "color": {"rgb": "#00c300"}, "max_step_px": 45},
            )
            views.append({"handle": track["handle"], "projection": matrix})
        for name, args, files in [
            ("stereo_reconstruct", {"views": views}, ["trajectory.json", "stereo.mp4", "xyz.csv"]),
            ("material_identify", material(), ["material.json"]),
            ("drive_redesign", mechanical(), ["drive.step", "designs.csv"]),
        ]:
            result = await call(name, args)
            for f in files:
                (folder / f).write_bytes(await read(call, result["handle"], f, result["sha256"][f]))
            (folder / (name + ".json")).write_text(json.dumps(result["summary"], indent=2))
    rows = json.loads((folder / "trajectory.json").read_bytes())
    missing = [i for i, r in enumerate(rows) if "xyz_mm" not in r]
    errors = [
        np.linalg.norm(r["xyz_mm"] - xyz)
        for r, xyz in zip(rows, truth, strict=True)
        if "xyz_mm" in r
    ]
    rmse = float(np.sqrt(np.mean(np.square(errors))))
    if missing != list(range(65, 71)) or rmse > 3:
        raise ValueError(f"Optical regression: missing {missing}, RMSE {rmse}")
    metrics = {"valid": len(errors), "unknown": missing, "rmse_mm": rmse}
    (folder / "synthetic_check.json").write_text(json.dumps(metrics, indent=2))
    print(metrics)
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--exe")
    args = parser.parse_args()
    asyncio.run(run(args.work, args.output, args.exe))

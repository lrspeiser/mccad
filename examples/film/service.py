"""From a plate assembly to a failed limit, changed hole pattern and a verified new model."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

from examples.film.access import EX, FPS, still, write
from examples.film.encode import INK, TEAL, font
from examples.film.replay import RED, H, W
from mccad.sequence import smooth

BASE = EX / "service" / "results"


class Study:
    def __init__(self, name, load, lost):
        with ZipFile(BASE / f"{name}.zip") as z:
            self.case = json.loads(z.read("service.json"))
            r = json.loads(z.read("response.json"))
            i, self.record = next(
                (i, v)
                for i, v in enumerate(r["fine"]["cases"])
                if v["load"] == load and v["released"] == lost
            )
            with np.load(io.BytesIO(z.read("service-fields.npz"))) as data:
                self.xy = data["xy"]
                self.tri = data["triangles"]
                self.u = data[f"case_{i}_xyz_mm"]
        self.width = self.case["width_mm"]
        self.depth = self.case["depth_mm"]
        self.group = []
        for ax in self.case["axes"]:
            # Interpolate hole-axis translation using the mean of the bore nodes.
            ids = np.where(
                np.abs(np.linalg.norm(self.xy - ax["xy"], axis=1) - ax["diameter_mm"] / 2) < 1e-5
            )[0]
            self.group.append((ax, self.u[ids].mean(axis=0)))
        colors = np.array(
            [[18, 61, 104], [18, 130, 154], [58, 188, 169], [242, 199, 91], [203, 61, 37]]
        )
        self.ramp = [
            tuple(int(np.interp(x, [0, 25, 50, 75, 100], a)) for a in colors.T) for x in range(101)
        ]
        self.cache = {}

    def panel(self, fraction=1):
        # Move the actual finite-element vertices along their 3D displacement vectors.
        fraction = smooth(fraction)
        if fraction in self.cache:
            return self.cache[fraction]
        im = Image.new("RGBA", (2 * W, 2 * H))
        d = ImageDraw.Draw(im)
        scale = 6.65
        magnification, full_scale = (
            (280, 0.035) if self.record["load"] == "side_pull" else (80, 0.35)
        )
        mag = magnification * fraction

        def project(xyz):
            m = np.array([[0.928, 0.372], [0.234, -0.585], [0, -0.777]])
            return (
                (
                    np.array([805, 406])
                    + (np.asarray(xyz) - [self.width / 2, self.depth / 2, 0]) @ m * scale
                )
                .round()
                .astype(int)
            )

        def label(x, y, s, size=37, color=INK):
            d.text((x, y), s, font=font(size, True), anchor="mm", fill=color)

        xyz = np.column_stack((self.xy, np.zeros(len(self.xy))))
        origin = project(
            [(0, 0, 0), (self.width, 0, 0), (self.width, self.depth, 0), (0, self.depth, 0)]
        )
        d.line([tuple(a) for a in origin] + [tuple(origin[0])], fill="#8098a8", width=4)
        pts = project(xyz + mag * self.u)
        val = np.clip(
            np.rint(abs(self.u[self.tri, 2].mean(axis=1)) * fraction * 100 / full_scale), 0, 100
        ).astype(int)
        for p, c in zip(pts[self.tri].reshape(-1, 6).tolist(), val, strict=True):
            d.polygon(p, fill=self.ramp[c])
        for ax, delta in self.group:
            u, v = project(np.array([*ax["xy"], 0]) + mag * delta)
            if ax["id"] == self.record["released"]:
                d.ellipse((u - 30, v - 30, u + 30, v + 30), fill="#fffcf3", outline=RED, width=7)
                for sign in (-1, 1):
                    d.line([u - 12, v - sign * 12, u + 12, v + sign * 12], fill=RED, width=6)
            else:
                fill = "#f8d181" if ax["group"] == "frame" else "#f6fafc"
                d.ellipse((u - 16, v - 16, u + 16, v + 16), fill=fill, outline=INK, width=3)
        for j, color in enumerate(self.ramp):
            d.rectangle((288 + 10 * j, 862, 298 + 10 * j, 891), fill=color)
        label(232, 879, "0")
        label(1412, 879, f"{full_scale:g} mm", 35)
        label(
            812, 967, f"Absolute vertical movement     /     Shape amplified {magnification}×", 34
        )
        result = im.resize((W, H), Image.Resampling.LANCZOS)
        if fraction in (0, 1):
            self.cache[fraction] = result
        return result


def movie(root, out):
    comparison = json.loads((BASE / "comparison.json").read_text())
    four, six, eight = comparison["robot"]["trials"]
    intact = Study("four", "lateral", None)
    fault = Study("four", "lateral", "frame_joint_3")
    revised = Study("robot", "lateral", "frame_joint_3")
    lab = Study("lab", "side_pull", "frame_joint_2")

    def frame(i):
        t = i / FPS
        title = "Robot instrument     /     Panel and frame attachments"
        color = TEAL
        if t < 10.5:
            pic = still(root, "four", i)
            sec = "01    /    BUILD FROM CAD"
            if t < 5:
                head = "Mount a circuit"
                lines = [
                    "160 × 96 mm panel",
                    "One instrument",
                    "Two support rails",
                    "",
                    "3 load cases",
                    "0.25 mm bend limit",
                ]
                foot = "Choose a sheet, housing and bolt pattern. Keep the panel within its limit after one attachment fails."
            else:
                head = "Four frame bolts"
                lines = [
                    "49 exported solids",
                    "4 housing joints",
                    "4 frame joints",
                    "",
                    "2.997 mm polycarbonate",
                    "163.08 g including rails",
                ]
                foot = "Gold screws mark the two sets of joints. Insertion paths and finishes are illustrative."
        elif t < 18.7:
            missing = t >= 14.5
            state = fault if missing else intact
            pic = state.panel((t - (14.5 if missing else 10.5)) / 1.35)
            color = RED if missing else TEAL
            sec = "02    /    LOAD THE PANEL"
            head = "Corner released" if missing else "All joints active"
            lines = [
                "6 g right, 2 g down",
                "Equivalent static load",
                "",
                f"Peak bend      {state.record['bend_mm']:.3f} mm",
                "Target             0.250 mm",
                "",
                "Rejected" if missing else "Within target",
            ]
            foot = (
                "The upper-right connection carries no force. The released corner is marked in red."
                if missing
                else "The panel view hides the housing and rails. Gold dots mark the four frame supports."
            )
        elif t < 24.3:
            pic = still(root, "robot", min(126, round(FPS * (t - 18.7))))
            sec = "03    /    CHANGE THE FASTENERS"
            head = "Add two supports"
            lines = [
                "Same sheet and circuit",
                "Revised panel holes",
                "Revised rail holes",
                "",
                "6 frame bolts",
                "57 exported solids",
            ]
            foot = "Outpace adds one bolt at the center of each rail, then rechecks fit and tool clearance."
        elif t < 28.7:
            pic = revised.panel((t - 24.3) / 1.2)
            sec = "04    /    REPEAT THE FAILURE"
            head = "Six frame bolts"
            lines = [
                "Same load and corner",
                "",
                "Peak bend      " + f"{revised.record['bend_mm']:.3f} mm",
                "Target             0.250 mm",
                "",
                f"Added mass   {six['mass_g'] - four['mass_g']:.2f} g",
                "33 cases per mesh",
            ]
            foot = "The six-bolt design meets the target. Outpace also checks a heavier eight-bolt option."
        elif t < 32.9:
            pic = still(root, "robot", min(126, round(FPS * (5.6 + max(0, t - 29) * 0.36))))
            sec = "05    /    COMPARE THE OPTIONS"
            head = "Least mass to pass"
            lines = [
                "Frame bolts     Mass      Bend",
                "",
                *[
                    f"{v['rail_bolts'] * 2}               {v['mass_g']:.1f} g     {v['peaks']['panel_bend_mm']:.3f} mm"
                    for v in (four, six, eight)
                ],
                "",
                "Larger of two meshes",
            ]
            foot = "Selected for review. STEP, DXF, drill schedules, electronics, joint forces and vendor lists are included."
        else:
            title = "Lab stage     /     Same solver, different requirement"
            sec = "06    /    ANOTHER APPLICATION"
            head = "A 500 g payload"
            pic = lab.panel()
            lines = [
                "External optical stage",
                "3 N side pull plus gravity",
                "",
                "0.120 mm bend limit",
                f"{lab.record['bend_mm']:.3f} mm on aluminum",
                "",
                "Frame joint released",
            ]
            foot = "The lab plate needed a different material. Both examples require physical validation."
        return title, foot, sec, head, lines, color, pic

    write(out, 37, frame)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    movie(args.root, args.out)

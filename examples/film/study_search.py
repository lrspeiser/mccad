"""Show exact support CAD, two rejected options and the final revision."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from examples.film.encode import INK, SLATE, TEAL, font, studio
from examples.film.first_part import verified
from examples.film.render import FINISH, configure
from examples.film.replay import RED, H, W, draw_edges, obj, paint, pipe, still, view


def editorial(summary, trials):
    visual = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(visual)
    d.text((47, 43), "Cross-section families", font=font(25, True), fill=INK)
    for index, (family, count) in enumerate(summary["architectures"].items()):
        y = 100 + 61 * index
        d.text((48, y), family.capitalize(), font=font(22, True), fill=INK)
        d.rounded_rectangle((208, y + 1, 208 + 380 * count / 128, y + 23), radius=5, fill=TEAL)
        d.text((615, y), str(count), font=font(22), fill=SLATE)
    d.text((48, 377), f"{summary['eligible']} met the screening limits", font=font(23), fill=INK)
    d.text(
        (48, 419),
        f"{len(trials)} advanced to exact CAD and finite element analysis",
        font=font(21),
        fill=SLATE,
    )
    return visual


def movie(workspace, output):
    proof = json.loads((workspace / "search-evidence.json").read_text())
    comparison = proof["comparisons"]["support-demo"]
    ranked = comparison["ranked"]
    summary = ranked["summary"]
    finals = {r["id"]: r for r in ranked["exact"]}
    ordered = [finals[k] for k in summary["planned_trials"]]
    first, second, winner = ordered
    assert winner["id"] == summary["chosen"]
    center = (70, 0, 0)
    scene = configure(W, 12, "CPU")
    scene.render.resolution_y = H
    project = view(scene, center, -68, 27, 178)
    wire = draw_edges(winner["step_readback"]["edges_mm"], project)
    FINISH.update({"search_fail": ("b84b34", 0.08, 0.37), "search_pass": ("157c84", 0.17, 0.35)})
    cache = output.parent / "search-stills"
    cache.mkdir(exist_ok=True)
    states = []
    for index, row in enumerate(ordered):
        exact = row["exact"]
        run = exact["asset"]["run"]
        manifest = json.loads((workspace / "v2" / run / "manifest.json").read_text())
        stl = verified(workspace, manifest, "part-carrier.stl")
        passed = exact["state"] == "passed"
        style = "search_pass" if passed else "search_fail"
        item = obj(scene, stl, f"Option {index + 1}", style, center)
        states.append(still(scene, cache / f"{index + 1}.png", [item]))

    def metric(row, name):
        return next(c["actual"] for c in row["exact"]["verification"] if c["metric"] == name)

    panels = (
        (
            0,
            "Design brief",
            "Blank project",
            ("140 mm cantilever span", "Maximum deflection 0.075 mm", "Maximum mass 60 g"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Screened options",
            f"{summary['unique']} candidates",
            (
                "4 cross-section families",
                f"{summary['pareto_count']} on the Pareto frontier",
                "Rank by mass, then deflection",
            ),
            TEAL,
            editorial(summary, ordered),
        ),
        (
            7,
            "Exact review",
            "STEP wireframe",
            ("Edges from the selected CAD", "Opened as one valid solid"),
            TEAL,
            wire,
        ),
        (
            10,
            "Exact trial 1",
            "Deflection fails",
            (f"{metric(first, 'fine_tip_mm'):.5f} mm > 0.075 mm", "1.0 mm wall · 30 mm wide"),
            RED,
            states[0],
        ),
        (
            14,
            "Exact trial 2",
            "Deflection fails",
            (f"{metric(second, 'fine_tip_mm'):.5f} mm > 0.075 mm", "1.5 mm wall · 22 mm wide"),
            RED,
            states[1],
        ),
        (
            18,
            "Exact trial 3",
            "Deflection passes",
            (f"{metric(winner, 'fine_tip_mm'):.5f} mm ≤ 0.075 mm", "1.5 mm wall · 26 mm wide"),
            TEAL,
            states[2],
        ),
        (
            22,
            "Editable revision",
            f"{metric(winner, 'solid_mass_g'):.2f} g",
            (
                "Exact option previewed and applied",
                f"Revision {proof['revision'][:8]}",
                "STEP plus editable source",
            ),
            TEAL,
            states[2],
        ),
    )
    bg = studio(1280, 720)
    fps, end = 15, 27
    with pipe(output, fps) as encoder:
        for i in range(end * fps):
            s = i / fps
            start, tag, headline, body, color, visual = max(
                (panel for panel in panels if panel[0] <= s), key=lambda panel: panel[0]
            )
            next_start = next((p[0] for p in panels if p[0] > start), end)
            frame = paint(
                bg,
                "Support design search",
                "Calculated using the actual candidate geometry",
                tag.upper(),
                headline,
                body,
                color,
                visual,
                (s - start) / (next_start - start),
            )
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Video encoder failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)

"""Replay the checked fixture and the actual decisions from the team demo."""

import argparse
import json
from pathlib import Path

from PIL import Image

from examples.film.encode import TEAL, studio
from examples.film.project_transfer import solid
from examples.film.render import FINISH
from examples.film.replay import RED, H, W, paint, pipe


def movie(out, output):
    trace = json.loads((out / "team-evidence.json").read_text())
    host = out / "server" / ".team" / "projects" / trace["project"]
    cache = out / "team-stills"
    cache.mkdir(exist_ok=True)
    assert trace["selected"]["interference_count"] == 0
    assert trace["conflict"]["interference_count"] == 1
    assert trace["reader_checkout_sha256"] == trace["second_editor_checkout_sha256"]
    FINISH.update(
        {"transfer-front": ("d59e30", 0.16, 0.37), "transfer-rear": ("317c74", 0.28, 0.31)}
    )
    baseline = solid(host, trace["baseline"], cache, "baseline")
    FINISH.update(
        {"transfer-front": ("de573c", 0.2, 0.32), "transfer-rear": ("a64730", 0.25, 0.35)}
    )
    overlap = solid(host, trace["conflict"], cache, "overlap")
    FINISH.update(
        {"transfer-front": ("3f789a", 0.28, 0.32), "transfer-rear": ("317c74", 0.3, 0.31)}
    )
    revised = solid(out / "offline", trace["reopened"], cache, "reopened")
    stages = (
        (
            0,
            "Blank team project",
            "Design brief",
            ("Two sensor mounting plates", "Keep 12 mm service clearance"),
            TEAL,
            Image.new("RGBA", (W, H)),
        ),
        (
            3,
            "Reviewer opens revision",
            "Comment pinned",
            ("Front plate occurrence", "Keep the service gap"),
            TEAL,
            baseline,
        ),
        (
            7,
            "Exact CAD preview",
            "82 mm width fails",
            ("Solid overlap between plates", "The preview blocks the edit"),
            RED,
            overlap,
        ),
        (
            12,
            "Concurrent edits",
            "Protect the revision",
            ("Apply the 60 mm design", "Reject a stale second edit"),
            TEAL,
            revised,
        ),
        (
            17,
            "Pinned version",
            "Two identical copies",
            (
                f"Revision {trace['applied_revision'][:8]}",
                f"{trace['service_gap_mm']:.0f} mm service gap",
                "Checked STEP and editable project",
            ),
            TEAL,
            revised,
        ),
        (
            22,
            "Offline handoff",
            "Reopen the same CAD",
            ("Revoked viewer access rejected", "Saved project rebuilds offline"),
            TEAL,
            revised,
        ),
    )
    bg, fps, duration = studio(1280, 720), 15, 27
    with pipe(output, fps) as encoder:
        for frame in range(fps * duration):
            elapsed = frame / fps
            start, caption, title, lines, color, visual = max(
                (stage for stage in stages if stage[0] <= elapsed), key=lambda x: x[0]
            )
            end = next((stage[0] for stage in stages if stage[0] > start), duration)
            page = paint(
                bg,
                "Shared sensor fixture",
                "Exact geometry, versioned review and portable STEP",
                caption.upper(),
                title,
                lines,
                color,
                visual,
                (elapsed - start) / (end - start),
            )
            encoder.stdin.write(page.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Film encoding failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    movie(args.workspace, args.output)

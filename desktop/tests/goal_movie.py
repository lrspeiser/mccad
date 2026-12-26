"""Make an instructional cut from GoalJourney's captured native panels. macOS, ffmpeg and say."""

from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import tempfile
from pathlib import Path

VOICE = [
    "Check an existing axle housing for a leak path into the bore.",
    "Rank the tradeoffs. Here, keeping lubricant in the bore matters more than mounting depth.",
    "Select the original step file, with no reference model.",
    "Outpace detects two openings into the axle bore.",
    "Select a marker. Both sections show zero wall thickness.",
    "Select both holes and compare options.",
    "Option A keeps them open. Option B leaves a one millimeter wall, at the cost of some depth.",
    "Turn on the marker and circle the wall on B.",
    "Request a one point five millimeter wall at both holes.",
    "Send the markup to Astra for a revised preview.",
    "Outpace checks both sections again. Each hole now has seven point four five millimeters of depth.",
    "Choose B. Review the tradeoff and confirm this design copy.",
    "Outpace saves the verified step file and your decision. The original stays unchanged.",
]


def command(*args):
    subprocess.run([str(s) for s in args], check=True)


def stamp(seconds):
    value = round(seconds * 1000)
    return (
        f"{value // 3600000:02}:{value // 60000 % 60:02}:{value // 1000 % 60:02},{value % 1000:03}"
    )


def render(take, output):
    frames = take / "frames"
    shots = json.loads((frames / "timeline.json").read_text())
    assert shots[-1]["key"] == "export"
    (report,) = (take / "workspace/desktop/goal-reviews").glob("*/review.json")
    review = json.loads(report.read_text())
    assert review["approved"]["choice"] == "B" and review["approved"]["source_unchanged"]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        blocks = list(
            itertools.groupby(shots, lambda v: v["caption"])
        )  # Build separate groups below.
        assert len(blocks) == len(VOICE)
        times = []
        track = []
        filters = []
        subs = []
        cursor = 0
        counts = []
        chapters = ["GOALS", "INSPECT", "COMPARE", "MARK UP", "RECHECK", "APPROVE"]
        for i, (caption, items) in enumerate(itertools.groupby(shots, lambda v: v["caption"])):
            items = list(items)
            speaker = folder / f"v{i}.aiff"
            command("/usr/bin/say", "-v", "Samantha", "-r", "169", "-o", speaker, VOICE[i])
            length = float(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "csv=p=0",
                        str(speaker),
                    ]
                )
            )
            track.extend(["-i", str(speaker)])
            timings = [max(1, round(d["seconds"] * 30)) for d in items]
            pad = max(0, round((length + 0.46) * 30) - sum(timings))
            timings[-1] += pad
            start = cursor / 30
            for frame, n in zip(items, timings, strict=True):
                assert "'" not in str(frames)
                times.extend(
                    [
                        "file '" + str(frames / frame["frame"]) + "'",
                        "option framerate 30",
                        f"duration {n / 30:.6f}",
                    ]
                )
                cursor += n
            end = cursor / 30
            subs.append(f"{i + 1}\n{stamp(start)} --> {stamp(end)}\n{VOICE[i]}\n")
            step = items[0]["step"]
            title = f"0{step}   /   {chapters[step - 1]}"
            for pos, label, x, sz, c in (
                ("title", title, 40, 22, "0x57E2C9"),
                ("sub", caption, 262, 24, "0xEAF6F5"),
            ):
                tx = folder / f"{pos}{i}"
                tx.write_text(label)
                font = (
                    "/System/Library/Fonts/Supplemental/Arial"
                    + (" Bold" if pos == "title" else "")
                    + ".ttf"
                )
                filters.append(
                    f"drawtext=fontfile='{font}':textfile='{tx}':fontsize={sz}:fontcolor={c}:x={x}:y=1070:enable='gte(t,{start:.6f})*lt(t,{end:.6f})'"
                )
            counts.append(
                f"[{i + 1}:a]aresample=44100,adelay=delays={round(start * 1000 + 100)}:all=1[v{i}]"
            )
        times.extend([times[-3], times[-2]])
        (folder / "frames.txt").write_text("\n".join(times) + "\n")
        output.with_suffix(".srt").write_text("\n".join(subs))
        stream = (
            "scale=1800:1028:flags=lanczos,setsar=1,pad=1800:1120:0:0:color=0x102528,"
            "drawbox=x=0:y=1028:w=iw:h=2:color=0x285154:t=fill,"
            + ",".join(filters)
            + ",fps=30,format=yuv420p"
        )
        audio = (
            ";".join(counts)
            + ";"
            + "".join(f"[v{j}]" for j in range(len(counts)))
            + f"amix=inputs={len(counts)}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=8,apad[out]"
        )
        command(
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            0,
            "-i",
            folder / "frames.txt",
            *track,
            "-filter_complex",
            audio,
            "-vf",
            stream,
            "-map",
            "0:v",
            "-map",
            "[out]",
            "-t",
            cursor / 30,
            "-c:v",
            "libx264",
            "-crf",
            16,
            "-preset",
            "fast",
            "-threads",
            6,
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            48000,
            "-metadata",
            "title=Outpace • STEP inspection | Axle housing",
            "-movflags",
            "+faststart",
            output,
        )
        print(output, cursor / 30, "seconds", len(shots), "captured frames")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("take", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.take.resolve(), args.output.resolve())

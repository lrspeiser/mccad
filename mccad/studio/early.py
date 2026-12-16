"""First five seconds, synchronized from clicks in two captured Studio conversations."""

import base64
import json
import os
import subprocess
import uuid
from pathlib import Path

from .report import public
from .session import load, root, save, state
from .timing import attach


def image(raw, kind):
    return f"data:image/{kind};base64," + base64.b64encode(raw).decode()


def capture(path, index, sent, turn, event):
    origin = sent["at"]
    detected = event["visibleAt"] - origin
    ink = event["inkAt"] - origin
    if (
        turn["ink"]
        or event["key"] != turn["preview"]["key"]
        or event["vendor"] != turn["preview"]["parameters"]["vendor"]
        or event["target"] not in event["targets"]
        or event["points"] < 2
        or not (0 <= detected <= ink < event["finished"] - origin < 5000)
        or event["undoAt"] < origin + 5000
    ):
        raise ValueError("Cannot verify the preview, stroke or unchanged prompt.")
    samples = sorted((int(p.stem.split("-")[-1]), p) for p in path.glob(f"e{index}-*.jpg"))
    if not samples or samples[0][0] > 500 or samples[-1][0] < 4800:
        raise ValueError("Incomplete first five seconds.")
    frames = []
    last = None
    for ms, p in samples:
        if ms > 5000:
            break
        # The landing screen can include a user's storage path. Share only layout views.
        if ms < detected:
            continue
        pixels = p.read_bytes()
        if pixels != last:
            frames.append([ms, image(pixels, "jpeg")])
        last = pixels
    visible = next(ms for ms, _ in frames if ms >= detected)
    drawn = next(ms for ms, _ in frames if ms >= ink)
    return {
        **turn["ui"],
        "model": turn["model"],
        "preview": visible,
        "detected": detected,
        "ink": ink,
        "stroke": drawn,
        "target": event["target"],
        "frames": frames,
    }


def lane(thread, directory):
    data = public(state(thread))
    path = directory / thread
    timings = load(path / "timing.json")
    if not timings or not timings.get("done") or len(data["turns"]) != 2:
        raise ValueError("Select two completed KitBot test chats with UI recordings.")
    attach(data)
    items = []
    for i, turn in enumerate(data["turns"]):
        rec = capture(path, i, timings["sent"][i], turn, timings["early"][i])
        rows = [r for r in data["revisions"] if r["turn"] == turn["token"]]
        rec["revisions"] = [
            {
                "at": row["shown_seconds"],
                "pass": row["passed"],
                "id": row["id"],
                "screen": image((path / f"r{row['id']}.png").read_bytes(), "png"),
            }
            for row in rows
        ]
        items.append(rec)
    return [t["text"] for t in data["turns"]], items


def generate(threads):
    directory = os.getenv("MCCAD_STUDIO_TIMINGS")
    if not directory or len(threads) != 2 or threads[0] == threads[1]:
        raise ValueError("Use /first5 with two different test chats and MCCAD_STUDIO_TIMINGS set.")
    a, left = lane(threads[0], Path(directory))
    b, right = lane(threads[1], Path(directory))
    if a != b:
        raise ValueError("The test prompts differed.")
    dest = root() / "reports" / uuid.uuid4().hex
    dest.mkdir(parents=True)
    payload = [left, right]
    save(
        dest / "first5.json",
        [
            [{k: v for k, v in t.items() if k not in ("frames", "revisions")} for t in side]
            for side in payload
        ],
    )
    template = Path(__file__).with_name("first5.html").read_text()
    page = template.replace("__RECORDING__", json.dumps(payload).replace("<", "\\u003c"))
    (dest / "index.html").write_text(page)
    result = {"status": "completed", "report": str(dest / "index.html")}
    binary = os.getenv("MCCAD_EXECUTABLE") or os.getenv("MCCAD_STUDIO_MOVIE_BIN")
    if binary:
        with (dest / "render.log").open("ab") as log:
            subprocess.run(
                [binary, "--kitbot-movie", str(dest)],
                timeout=240,
                check=True,
                stdout=log,
                stderr=log,
            )
        target = dest / "First5.mp4"
        next(dest.glob("KitBot-*.mp4")).replace(target)
        result["movie"] = str(target)
    return result

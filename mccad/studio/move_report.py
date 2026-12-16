"""Create a portable comparison from real Studio marker test-user receipts."""

import base64
import hashlib
import json
import math
import os
import uuid
from pathlib import Path

from .session import load, root, save, state


def capture(thread, directory):
    s = state(thread)
    src = directory / thread
    t = load(src / "timing.json")
    if not t or not t.get("done") or t["thread"] != thread or len(s["turns"]) != 2:
        raise ValueError("Expected the completed two-turn marker test and its UI captures")
    first, review = s["turns"]
    q = review["preview"]
    base = next(r for r in s["revisions"] if r["id"] == t["parent"])
    after = next(r for r in s["revisions"] if r["id"] == t["revision"])
    motion = next(c for c in after["plan"]["checks"] if c["name"] == "Battery translation")
    if (
        first["text"] != t["first"]
        or first["provider"] != t["provider"]
        or review["provider"] != t["reviewer"]
        or not review.get("reviewed")
        or review["status"] != "answered"
        or review["text"] != "Move it two inches toward the frame center."
        or not review["ink"]
        or review["ink"][0]["revision"] != base["id"]
        or t["key"] != q["key"]
        or q["move"] != t["match"]
        or base["turn"] != first["id"]
        or after["turn"] != review["id"]
        or after["parent"] != base["id"]
        or after["parameters"] != q["parameters"]
        or not after["passed"]
        or not after["audit"]["ok"]
        or not motion["ok"]
        or motion["value"] != 50.8
        or motion["occurrences"] != 40
        or not math.isclose(math.dist(t["from"], t["position"]), 50.8, abs_tol=1e-5)
        or t["distance"] != motion
        or after["export"]["status"] != "ready"
    ):
        raise ValueError("The marker, geometry and review receipts do not match")
    for key, row in (("oldGap", base), ("gap", after)):
        if t[key] != next(
            c["value"] for c in row["plan"]["checks"] if c["name"] == "Battery service corridor"
        ):
            raise ValueError("Clearance does not match")
    with Path(after["receipt"]["file"]).open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != after["receipt"]["sha256"]:
            raise ValueError("STEP no longer matches its receipt")
    pictures = {}
    for name in ["circle", "choice", "preview", "checked", "review", "verified"]:
        img = (src / (name + ".png")).read_bytes()
        if not img.startswith(b"\x89PNG"):
            raise ValueError("Invalid image capture")
        pictures[name] = "data:image/png;base64," + base64.b64encode(img).decode()

    def at(name):
        return int((src / (name + ".ms")).read_text())

    if (
        not t["ask"]
        <= t["choice"]
        <= at("choice")
        <= t["send"]
        <= t["preview"]
        <= at("preview")
        <= t["checked"]
    ):
        raise ValueError("Invalid timing order")
    return {
        "designer": first["model"],
        "reviewer": review["model"],
        "before": base["id"],
        "after": after["id"],
        "from": t["from"],
        "to": t["position"],
        "measured": motion,
        "oldGap": t["oldGap"],
        "gap": t["gap"],
        "clarification": at("choice") - t["ask"],
        "visible": at("preview") - t["send"],
        "total": at("preview") - t["ask"],
        "checked": t["checked"] - t["send"],
        "review": t["review"] - t["send"],
        "ready": t["ready"] - t["send"],
        "sha256": after["receipt"]["sha256"],
        "solids": after["receipt"]["solids"],
        "classifier": q["move"]["model"],
        "pictures": pictures,
    }


def generate(threads):
    directory = os.getenv("MCCAD_STUDIO_TIMINGS")
    if not directory or not 1 <= len(threads) <= 2:
        raise ValueError("Use /moves with one or two recorded chats and MCCAD_STUDIO_TIMINGS set.")
    lanes = [capture(name, Path(directory)) for name in threads]
    dest = root() / "reports" / uuid.uuid4().hex
    dest.mkdir(parents=True)
    save(dest / "move.json", [{k: v for k, v in row.items() if k != "pictures"} for row in lanes])
    html = Path(__file__).with_name("move.html").read_text()
    (dest / "index.html").write_text(
        html.replace("__MOVES__", json.dumps(lanes).replace("<", "\\u003c"))
    )
    return {"status": "completed", "report": str(dest / "index.html")}

"""Compile offline, zoomable Studio captures with checked assembly receipts."""

import base64
import json
import os
import re
import uuid
from pathlib import Path

from .board import folder
from .session import load, root, save
from .stock import digest


def capture(base, name):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", name):
        raise ValueError("Invalid capture name")
    path = base / name
    timing = load(path / "timing.json")
    if not timing:
        raise ValueError("Missing Studio UI capture")
    board = folder(timing["thread"])
    s = load(board / "state.json")
    job = s["job"]
    edit = job["edit"]
    if (
        job["id"] != timing["operation"]
        or edit["target"] != timing["part"]
        or edit["distance"] != timing["distance"]
        or edit["delta"] != timing["delta"]
        or edit["name"] != timing["title"]
        or edit["from"] != timing["center"]
        or edit["to"] != timing["target"]
        or not edit["circle"]
        or not edit["arrow"]
    ):
        raise ValueError("The MCP gesture and view do not match")
    ready = job["status"] == "ready"
    if ready:
        r = job["receipt"]
        if (
            not timing.get("done")
            or r != timing["receipt"]
            or r["placements"] != timing["total"]
            or r["sha256"] != digest(board / job["id"] / "assembly.step")
            or set(s["offsets"]) != set(edit["members"])
            or s["revision"] != 1
            or any(offset != edit["delta"] for offset in s["offsets"].values())
        ):
            raise ValueError("The export and requested placements do not match")
    elif (
        job["status"] != "failed"
        or s["revision"] != 0
        or s["offsets"]
        or timing.get("error") != job["error"]
        or "Move blocked" not in job["error"]
    ):
        raise ValueError("Expected a verified revision or a blocked collision")

    def elapsed(frame, start):
        return int((path / (frame + ".ms")).read_text()) - timing[start]

    end = "verified" if ready else "failure"
    return {
        "case": timing["test"],
        "name": edit["name"],
        "part": edit["target"],
        "count": timing["total"],
        "view": edit["view"],
        "delta": edit["delta"],
        "distance": edit["distance"],
        "selection": elapsed("circle", "circle"),
        "preview": elapsed("preview", "release"),
        "check": timing["checked"] - timing["apply"] if ready else elapsed(end, "apply"),
        "completion": timing["ready"] - timing["apply"] if ready else None,
        "error": job.get("error"),
        "sha256": job.get("receipt", {}).get("sha256"),
        "new_invalid": job.get("receipt", {}).get("new_invalid_ids"),
        "max_mm": job.get("receipt", {}).get("max_difference_mm"),
        "pictures": {
            k: "data:image/png;base64,"
            + base64.b64encode((path / (k + ".png")).read_bytes()).decode()
            for k in ("circle", "arrow", "preview", end)
        },
    }


def generate(names):
    base = os.getenv("MCCAD_STUDIO_TIMINGS")
    if not base or not 1 <= len(names) <= 6:
        raise ValueError("Select one to six captures in MCCAD_STUDIO_TIMINGS")
    runs = [capture(Path(base), name) for name in names]
    dest = root() / "reports" / uuid.uuid4().hex
    dest.mkdir(parents=True)
    save(dest / "arrow.json", [{k: v for k, v in r.items() if k != "pictures"} for r in runs])
    template = Path(__file__).with_name("arrow.html").read_text()
    (dest / "index.html").write_text(
        template.replace("__ARROWS__", json.dumps(runs).replace("<", "\\u003c"))
    )
    return {"status": "completed", "report": str(dest / "index.html")}

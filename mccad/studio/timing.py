"""Validate optional app test-user timing receipts against the MCP transcript."""

import base64
import json
import os
from pathlib import Path


def attach(data):
    directory = os.getenv("MCCAD_STUDIO_TIMINGS")
    if not directory:
        return
    path = Path(directory) / data["thread"]
    capture = path / "timing.json"
    if not capture.is_file():
        return
    timings = json.loads(capture.read_text())
    if (
        not timings.get("done")
        or timings["thread"] != data["thread"]
        or timings["last"] != data["turns"][-1]["token"]
    ):
        raise ValueError("The UI timing trace does not match the completed conversation")
    for sent, reply, turn in zip(timings["sent"], timings["received"], data["turns"], strict=True):
        if (
            sent["text"] != turn["text"]
            or reply["started"] != turn["started"]
            or turn["provider"] != timings["provider"]
        ):
            raise ValueError("The UI prompt, start time or selected model changed")
        origin = sent["at"]
        rows = [r for r in data["revisions"] if r["turn"] == turn["token"]]
        for r in rows:
            view = next(m for m in timings["seen"] if m["id"] == r["id"])
            if (
                r["passed"] != view["passed"]
                or view["vendor"] != r["parameters"]["vendor"]
                or view["at"] < origin
            ):
                raise ValueError("UI revision mismatch")
            r["shown_seconds"] = (view["at"] - origin) / 1000
            if "receipt" in r:
                step = next(m for m in timings["steps"] if m["id"] == r["id"])
                if (
                    step["job"]["id"] != r["export"]["id"]
                    or step["solids"] != r["receipt"]["solids"]
                ):
                    raise ValueError("UI export mismatch")
                r["ready_seconds"] = (step["at"] - origin) / 1000
        first = next(m for m in timings["seen"] if m["id"] == rows[0]["id"])
        ok = next(r for r in rows if r["passed"])
        ready = next(r for r in rows if "receipt" in r)
        ui = {
            "first": rows[0]["shown_seconds"],
            "feedback_enabled": first["controls"],
            "pass": ok["shown_seconds"],
            "reply": (reply["at"] - origin) / 1000,
            "ready": ready["ready_seconds"],
            "through_queue": sent["queued"],
            "click_to_start": round(turn["started"] - origin / 1000, 3),
            "queue": round(reply["queue"], 3),
            "attempts": sum(c["tool"] == "revise_design" for c in turn["calls"]),
        }
        turn["ui"] = ui
        # Only explicitly configured QA captures, never desktop screenshots or private windows.
        pic = path / ("r" + str(rows[0]["id"]) + ".png")
        if pic.is_file():
            turn["screen"] = base64.b64encode(pic.read_bytes()).decode()

"""Build the offline trace and real CAD views from saved chat receipts."""

import base64
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .session import folder, root, save, state
from .timing import attach


def public(s):
    import copy
    import re

    payload = copy.deepcopy(s)
    for t in payload["turns"]:
        t["token"] = t.pop("id", None)
        t["reply"] = re.sub(r"\]\(<?/[^)]+\)", "](local STEP)", t.get("reply", ""))
        t["reply"] = t["reply"].replace(str(root()), "[local study]")
        for c in t["calls"]:
            result = c.get("result", {})
            if "file" in result:
                result["file"] = Path(result["file"]).name
    for r in payload["revisions"]:
        if "export" in r:
            r["export"].pop("pid", None)
        if "receipt" in r:
            r["receipt"]["file"] = r["path"] + "/drivebase.step"
    return payload


def generate(threads, movie=False):
    if not 1 <= len(threads) <= 3:
        raise ValueError("Choose one to three chats")
    app = os.getenv("MCCAD_EXECUTABLE")
    bundle = []
    dest = root() / "reports" / uuid.uuid4().hex
    dest.mkdir(parents=True)
    for name in threads:
        s = state(name)
        if not s["turns"]:
            raise ValueError("No chat " + name)
        if s["turns"][-1]["status"] == "running":
            raise ValueError("A chat is still running")
        if any(
            r.get("export", {}).get("status") in ("queued", "starting", "writing", "checking")
            for r in s["revisions"]
        ):
            raise ValueError(
                "STEP readback is still running. After verification, use Replay again."
            )
        safe = public(s)
        attach(safe)
        payload = safe | {
            "turns": [{k: v for k, v in t.items() if k != "screen"} for t in safe["turns"]]
        }
        save(dest / (name + ".json"), payload)
        if s["revisions"]:
            cmd = (
                [app, "--studio-render", name]
                if app
                else [sys.executable, "-m", "mccad.studio.render", name]
            )
            with (dest / "render.log").open("ab") as log:
                subprocess.run(cmd, timeout=1200, check=True, stdout=log, stderr=log)
            for r in safe["revisions"]:
                for view in ["iso", "top"]:
                    path = folder(name) / r["path"] / (view + ".png")
                    r[view] = base64.b64encode(path.read_bytes()).decode()
        bundle.append(safe)
    template = Path(__file__).with_name("replay.html").read_text()
    data = json.dumps(bundle, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    (dest / "index.html").write_text(template.replace("__STUDIES__", data))
    save(dest / "inputs.json", {"threads": threads, "generated": time.time()})
    result = {"status": "completed", "report": str(dest / "index.html"), "threads": threads}
    if movie:
        binary = app or os.environ.get("MCCAD_STUDIO_MOVIE_BIN")
        if not binary:
            raise RuntimeError("Movie export requires the Outpace Mac application.")
        with (dest / "render.log").open("ab") as log:
            subprocess.run(
                [binary, "--kitbot-movie", str(dest)],
                timeout=360,
                check=True,
                stdout=log,
                stderr=log,
            )
        output = dest / "Comparison.mp4"
        next(dest.glob("KitBot-*.mp4")).replace(output)
        result["movie"] = str(output)
    return result

"""Print progress without dumping input images or hidden references."""

import json
import time
from pathlib import Path

for f in sorted(Path("runs").glob("*/*/start.json")):
    p = f.parent
    meta = json.loads(f.read_text())
    elapsed = round(time.time() - meta["time"])
    calls = json.loads((p / "calls.json").read_text()) if (p / "calls.json").exists() else []
    status = "working"
    if (p / "result.json").exists():
        r = json.loads((p / "result.json").read_text())
        status = "timeout" if r["timeout"] else "failed" if r["returncode"] else "complete"
        elapsed = round(r["seconds"])
    if (p / "evaluation/grade.json").exists():
        grade = json.loads((p / "evaluation/grade.json").read_text())
        status += f" · {100 * grade['score']:.2f}/100"
    print(p, f"{elapsed}s", len(calls), "calls", len(list(p.glob("v*/elapsed"))), "saves", status)

"""Grade immutable T2 exports with the pinned BenchCAD verifier, outside model turns."""

import fcntl
import hashlib
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROVIDERS = ("codex", "claude", "gemini")
CASES = [f"T2-case{i:03d}" for i in range(1, 6)]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def manifest(d):
    name = d.parent.name
    result = json.loads((d / "result.json").read_text())
    spec = json.loads((Path("staged") / name / "inputs.json").read_text())
    assert result["case"] == name and result["provider"] == d.name
    paths = [
        d / x
        for x in (
            "prompt.txt",
            "result.json",
            "command.json",
            "start.json",
            "chat.json",
            "CANARY.txt",
        )
    ]
    for f, h in spec["sha256"].items():
        assert digest(d / "source" / f) == h
    if result["answer"]:
        folder = d / result["answer"] / "submission"
        assert folder.is_dir() and folder.resolve().is_relative_to(d.resolve())
        paths.extend(p for p in folder.rglob("*") if p.is_file())
    if (d / "calls.json").exists():
        rows = json.loads((d / "calls.json").read_text())
        assert len(rows) <= 24 and all(x["at"] <= 900 for x in rows)
        paths.append(d / "calls.json")
    return {str(p.relative_to(d)): digest(p) for p in paths}


def grade(d):
    from measure import process
    from poses import diagnostic
    from score import grade as evaluate

    public = Path("public")
    case = public / "task2/cases" / d.parent.name[3:]
    before = manifest(d)
    saved = d / "frozen.json"
    if saved.exists():
        assert before == json.loads(saved.read_text())
    else:
        saved.write_text(json.dumps(before, indent=2))
    meta = json.loads((d / "result.json").read_text())
    if meta["answer"] or meta["timeout"] or (meta["returncode"] == 0 and meta["reply"]):
        if not (d / "evaluation/grade.json").exists():
            evaluate(d, public)
        # The providers share one set of reference meshes per case.
        with (d.parent / ".measure.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            process(case, d.parent, arms=[d.name])
        if (d / "geometry.json").is_file():
            diagnostic(d, case)
    else:
        print("Provider did not complete this attempt", d)
    assert manifest(d) == before
    (d / "judged").touch()


if __name__ == "__main__":
    if Path("blind-review").exists() and not Path("sealed.json").is_file():
        raise RuntimeError("Seal all correction turns before scoring")
    if sys.argv[1:]:
        grade(Path(sys.argv[1]))
    else:
        assert (
            subprocess.check_output(["git", "-C", "tools", "rev-parse", "HEAD"], text=True).strip()
            == "b3e96f65c015d5d83e5163eaf0bfa15197a6db2b"
        )

        def wait_for_trial(d):
            while not (d / "chat.json").exists():
                time.sleep(3)
            if not (d / "judged").exists():
                print("Scoring", d, flush=True)
                with (d / "judge.log").open("a") as log:
                    subprocess.run(
                        [sys.executable, "-B", __file__, str(d)],
                        stdout=log,
                        stderr=log,
                        check=True,
                    )

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(
                pool.map(
                    wait_for_trial, (Path("runs") / name / p for name in CASES for p in PROVIDERS)
                )
            )

"""Optional private, parallel grading after BOTH candidates in a pair are frozen."""

import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from watch import one


def run(case):
    path = Path("runs") / case
    before = {}
    for arm in ("stock", "outpace"):
        work = path / arm
        info = json.loads((work / "result.json").read_text())
        if not info["answer"]:
            raise ValueError(f"No saved model for {work}")
        revision = work / info["answer"]
        for a in revision.rglob("*"):
            if a.is_file() and (a.suffix == ".step" or a.name in ("answer.py", "instances.json")):
                before[str(a)] = hashlib.sha256(a.read_bytes()).hexdigest()
    Path(case + ".frozen.json").write_text(json.dumps(before, indent=2))
    print("frozen pair", case, flush=True)
    with ThreadPoolExecutor(2) as pool:
        list(
            pool.map(
                one,
                [
                    path / a
                    for a in ("stock", "outpace")
                    if not (path / a / "evaluation/grade.json").exists()
                ],
            )
        )
    assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest() == v for k, v in before.items())
    base = Path(__file__).parent
    subprocess.run([sys.executable, str(base / "measure.py"), case], timeout=600, check=True)
    extra = "surface.py" if case.startswith("T1") else "poses.py"
    subprocess.run([sys.executable, str(base / extra), case], timeout=600, check=True)
    print("finished", case, flush=True)


if __name__ == "__main__":
    src = Path(sys.argv[1]).resolve()
    assert (Path("public") / "task1").exists() and src != Path("runs").resolve()
    Path("runs").mkdir(exist_ok=True)
    os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    jobs = {}
    with ThreadPoolExecutor(2) as pool:
        while len(jobs) < 10:
            for pair in sorted(src.glob("T?-case00[1-5]")):
                if pair.name in jobs or not all(
                    (pair / arm / "chat.json").exists() for arm in ("stock", "outpace")
                ):
                    continue
                dest = Path("runs") / pair.name
                if not dest.exists():
                    dest.symlink_to(pair, target_is_directory=True)
                assert dest.resolve() == pair
                jobs[pair.name] = pool.submit(run, pair.name)
            if len(jobs) < 10:
                time.sleep(5)
        for job in jobs.values():
            job.result()

"""Score the immutable exported answer after each completed turn in isolated processes."""

import concurrent.futures
import os
import subprocess
import sys
import time
from pathlib import Path


def one(p):
    env = {
        **os.environ,
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
    }
    with (p / "score.log").open("w") as out:
        res = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("score.py")), str(p), "public"],
            stdout=out,
            stderr=subprocess.STDOUT,
            env=env,
            timeout=1200,
            check=True,
        )
    return res.returncode


if __name__ == "__main__":
    pool = concurrent.futures.ThreadPoolExecutor(2)
    jobs = {}
    while True:
        completed = list(Path("runs").glob("*/*/result.json"))
        for f in completed:
            p = f.parent
            if p in jobs or (p / "evaluation/grade.json").exists():
                continue
            print("grading", p, flush=True)
            jobs[p] = pool.submit(one, p)
        if len(completed) >= 20 or "--once" in sys.argv:
            break
        time.sleep(5)
    pool.shutdown()
    for p, j in jobs.items():
        print(p, j.result())

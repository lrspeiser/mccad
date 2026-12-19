"""Create identical input-only folders using the official rasterizer."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from envs.common import episode
from envs.common.sandbox import Sandbox


def stage(case, dest):
    os.environ["CADENV_LOCAL"] = "1"  # use Sandbox for staging only
    if dest.exists():
        raise FileExistsError(dest)
    staged = Sandbox(case, dest / "input").dir
    assert not any(
        p.name in ("gt", "case.json") or p.suffix == ".pdf" or p.is_symlink()
        for p in staged.rglob("*")
    )
    canary = case.parents[1] / "CANARY.txt"
    if canary.exists():
        shutil.copyfile(canary, dest / "CANARY.txt")
    instruction = (
        episode._task_brief(case)
        + "\nAvailable files:\n"
        + "\n".join(episode._listing(staged))
        + "\nimport tools:\n"
        + episode.tools_help(case)
    )
    if (staged / "bom.json").exists():
        bom = json.loads((staged / "bom.json").read_text())
        instruction += "\nBill of materials: " + json.dumps(bom, separators=(",", ":"))
    (dest / "brief.txt").write_text(instruction)
    meta = {
        "images": [str(p.relative_to(staged)) for p in episode._seed_images(staged)],
        "sha256": {
            str(p.relative_to(staged)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in staged.rglob("*")
            if p.is_file()
        },
    }
    (dest / "inputs.json").write_text(json.dumps(meta, indent=2))
    print(dest, len(meta["sha256"]), "files", meta["images"], flush=True)


if __name__ == "__main__":
    src, root = map(Path, sys.argv[1:])
    for task in (1, 2):
        for case in sorted((src / f"task{task}" / "cases").iterdir()):
            stage(case, root / f"T{task}-{case.name}")

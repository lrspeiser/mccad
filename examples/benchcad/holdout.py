"""Local blind assembly trials. Use separate, private roots for placement and build."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

import fetch
import run
import stage

GROUPS = {"placement": (2, (6, 7, 8)), "build": (5, (1, 2, 3))}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(group):
    task, numbers = GROUPS[group]
    names = [f"case{i:03d}" for i in numbers]
    if Path("runs").exists() or Path("staged").exists():
        raise FileExistsError("Choose a fresh evaluation directory")
    fetch.main(Path("public"), tuple(f"task{task}/cases/{n}/" for n in names), (task,))
    inputs = {}
    for name in names:
        out = Path("staged") / f"T{task}-{name}"
        stage.stage(Path(f"public/task{task}/cases") / name, out)
        inputs[out.name] = digest(out / "inputs.json")
    Path("frozen-inputs.json").write_text(json.dumps(inputs, indent=2))


async def solve(group):
    inputs = json.loads(Path("frozen-inputs.json").read_text())
    task, numbers = GROUPS[group]
    if set(inputs) != {f"T{task}-case{n:03d}" for n in numbers}:
        raise ValueError("The staged cases belong to a different group")
    tasks = []
    for name, checksum in inputs.items():
        src = Path("staged", name).resolve()
        assert digest(src / "inputs.json") == checksum
        dest = Path("runs", name, "outpace").resolve()
        if not dest.exists():
            tasks.append(run.run(src, dest, "outpace"))
    await asyncio.gather(*tasks)


def grade(name):
    """No verifier is invoked until the turn and its input-only MCP session have closed."""
    import measure
    import poses
    from watch import one

    run_dir = Path("runs", name, "outpace")
    meta = json.loads((run_dir / "result.json").read_text())
    if not (run_dir / "chat.json").exists():
        raise RuntimeError("Wait for the chat to finish")
    inputs = json.loads(Path("frozen-inputs.json").read_text())
    assert inputs[name] == digest(Path("staged", name, "inputs.json"))
    snapshot = Path(name + ".frozen.json")
    files = [run_dir / "result.json", run_dir / "chat.json"]
    if meta["answer"]:
        files.extend(f for f in sorted((run_dir / meta["answer"]).rglob("*")) if f.is_file())
    hashes = {str(p): digest(p) for p in files}
    if snapshot.exists():
        assert hashes == json.loads(snapshot.read_text())
    else:
        snapshot.write_text(json.dumps(hashes, indent=2))
    if not (run_dir / "evaluation/grade.json").exists():
        one(run_dir)
    assert all(digest(Path(k)) == v for k, v in hashes.items())
    if meta["answer"]:
        task, case = name.split("-")
        src = Path("public", "task" + task[1], "cases", case)
        measure.process(src, run_dir.parent)
        if task == "T2" and not (run_dir / "orientation.json").exists():
            poses.diagnostic(run_dir, src)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=GROUPS)
    parser.add_argument("action", choices=("prepare", "run", "grade"))
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.group)
    elif args.action == "run":
        asyncio.run(solve(args.group))
    else:
        task, numbers = GROUPS[args.group]
        for number in numbers:
            grade(f"T{task}-case{number:03d}")

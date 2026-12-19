"""Build a private, offline 3D comparison from frozen local benchmark runs."""

import json
from pathlib import Path

from holdout import GROUPS, digest


def read(p):
    return json.loads(p.read_text())


def review(root, name):
    run = root / "runs" / name
    folder = run / "outpace"
    record = read(folder / "result.json")
    assert record["case"] == name and record["arm"] == "outpace"
    frozen = read(root / (name + ".frozen.json"))
    for path, checksum in frozen.items():
        assert digest(root / path) == checksum
    staged = root / "staged" / name / "inputs.json"
    assert digest(staged) == read(root / "frozen-inputs.json")[name]
    manifest = read(staged)
    source = folder / "source"
    command = read(folder / "command.json")
    for image in manifest["images"]:
        assert str((source / image).resolve()) in command
    for file, checksum in manifest["sha256"].items():
        assert digest(source / file) == checksum
    start = read(folder / "start.json")
    assert start["model"] == "gpt-6.3-astra" and start["effort"] == "xhigh"
    calls = read(folder / "calls.json")
    assert len(calls) <= 24
    task, case = name.split("-")
    ref = root / "public" / ("task" + task[1]) / "cases" / case / "gt/gt.step"
    grade = read(folder / "evaluation/grade.json")
    if not record["answer"]:
        raise RuntimeError(f"{name} has no exported geometry, see result.json")
    assert grade["gt_sha256"] == digest(ref)
    geometry = read(folder / "geometry.json")
    supplied = read(source / "bom.json")["items"]
    parts = {p["part_id"]: p["mean"] for p in grade.get("avg_part_detail", {}).get("per_type", [])}
    made = {p["part_id"]: parts[p["part_id"]] for p in supplied if p["source"] == "drawing"}
    labels = read(root / "labels.json") if (root / "labels.json").exists() else {}
    return {
        "name": name,
        "label": labels.get(name, name),
        "seconds": record["seconds"],
        "calls": len(calls),
        "builds": sum(c["name"] == "build" for c in calls),
        "timeout": record["timeout"],
        "score": grade["score"],
        "asm": grade["asm_v1_detail"]["asm_v1"],
        "part": grade.get("avg_part"),
        "made": made,
        "drawing": str(source / "drawing.png"),
        "links": [str(ref), str(folder / "evaluation/model.step")],
        "pair": [read(run / "reference/geometry.json"), geometry],
        "meshes": [read(run / arm / "mesh.json") for arm in ("reference", "outpace")],
    }


def report(group):
    task, numbers = GROUPS[group]
    root = Path(".")
    rows = [review(root, f"T{task}-case{n:03d}") for n in numbers]
    data = json.dumps(rows, separators=(",", ":")).replace("<", "\\u003c")
    template = Path(__file__).with_name("holdout.html").read_text()
    script = Path("holdout.min.js").read_text().replace("</script", "<\\/script")
    canary = (root / "public" / f"task{task}" / "CANARY.txt").read_text()
    from html import escape

    Path("Holdout.html").write_text(
        template.replace("CANARY_HERE", escape(canary))
        .replace("BUNDLE_HERE", script)
        .replace("ROWS_HERE", data)
    )
    for row in rows:
        print(row["name"], row["score"], row["seconds"])


if __name__ == "__main__":
    import sys

    report(sys.argv[1])

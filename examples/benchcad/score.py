"""Run only after a turn ends. Only this evaluator handles GT."""

import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path


def score_assembly(case, artifact, tmp):
    """Call the pinned T2 and T5 headline metrics with the exact same rebuilt instances as score_case.
    Skip legacy metrics and scoring individual parts already supplied unchanged.
    """
    from envs.common import submission as sub
    from envs.common.asm_v1 import asm_v1
    from envs.common.avg_part import avg_part
    from envs.common.score_asm import instances
    from envs.common.score_case import load_task
    from envs.verifiers.assembly import (
        _zero_types,
        avg_part_types,
        headline_metric,
        orientation_is_pinned,
        scale_mode,
    )

    refdir = Path(tmp) / "ref"
    refdir.mkdir()
    task = load_task(case)
    metric = headline_metric(task)
    assert metric in ("asm_v1", "part_x_asm_v1") and scale_mode(task) == "fixed"
    cand = sub.parse(artifact, case_dir=case)
    pred = sub.materialise(cand, Path(tmp))
    ref = sub.materialise(sub.parse(sub.reference_submission(case, refdir), case_dir=case), refdir)
    gt = case / "gt/gt.step"
    res = asm_v1(
        gt,
        pred,
        case,
        pinned=orientation_is_pinned(case, task),
        gi=instances(ref),
        pi=instances(pred),
        scale=scale_mode(task),
    )
    if res.get("error"):
        raise ValueError(res["error"])
    result = {
        "asm_v1_detail": res,
        "asm_v1": res["asm_v1"],
        "metric": metric,
        "score": res["asm_v1"],
        "submission": cand.record(),
        "gt_sha256": hashlib.sha256(gt.read_bytes()).hexdigest(),
    }
    if metric == "part_x_asm_v1":
        parts = avg_part(
            case,
            pred,
            orientation="pinned" if orientation_is_pinned(case, task) else "free",
            pose_mode=task["verify"]["pose_mode"],
            asm=res,
            types=avg_part_types(task),
            parts=cand.parts,
        )
        if parts.get("error") or parts.get("avg_part") is None:
            raise ValueError(parts.get("error") or parts.get("unscorable_reason"))
        if cand.zeroed_types:
            parts = _zero_types(parts, cand.zeroed_types)
        result["avg_part_detail"] = parts
        result["avg_part"] = parts["avg_part"]
        result["score"] = result[metric] = result["asm_v1"] * result["avg_part"]
    return result


def score(case, folder, output):
    from envs.common import submission
    from envs.common.score_case import score_case

    output.mkdir(exist_ok=True, parents=True)
    is_asm = (case / "input/bom.json").exists()
    artifact = folder / ("submission" if is_asm else "final.step")
    with tempfile.TemporaryDirectory(prefix="grade-", dir=output) as tmp:
        old = tempfile.tempdir
        tempfile.tempdir = str(Path(tmp).resolve())
        try:
            # T5 evaluates the missing parts as well as their placement.
            if is_asm:
                r = score_assembly(case, artifact, tmp)
            else:
                r = score_case(case, artifact)
        finally:
            tempfile.tempdir = old
    assert (
        "score" in r
        and r.get("gt_sha256") == hashlib.sha256((case / "gt/gt.step").read_bytes()).hexdigest()
    ), str(r)[:500]
    if is_asm:
        sub = submission.parse(artifact, case_dir=case)
        submission.write_step(sub, output / "model.step")
    else:
        shutil.copyfile(artifact, output / "model.step")
    print(output, round(r["score"], 5), r.get("error", "OK"), flush=True)
    (output / "grade.json").write_text(json.dumps(r, indent=2, default=lambda a: a.tolist()))
    return r


def grade(run, public):
    start = time.monotonic()
    meta = json.loads((run / "result.json").read_text())
    task, c = meta["case"].split("-")
    case = public / ("task" + task[1]) / "cases" / c
    output = run / "evaluation"
    output.mkdir(exist_ok=True)
    if not meta["answer"]:
        if meta["returncode"] and not meta["timeout"]:
            raise RuntimeError("Provider failed, not a zero.")
        (output / "grade.json").write_text(json.dumps({"score": 0, "error": "No saved answer"}))
        return
    score(case, run / meta["answer"], output)
    (output / "seconds").write_text(str(time.monotonic() - start))


if __name__ == "__main__":
    if sys.argv[1] == "test":
        score(*map(Path, sys.argv[2:]))
    else:
        import fcntl

        run, public = map(Path, sys.argv[1:])
        with (run / ".grade.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not (run / "evaluation/grade.json").exists():
                grade(run, public)

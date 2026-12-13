"""Reproduce a bracket redesign and a two-load fixture with the same solver."""

import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.installed_runs import fixture
from mccad.packages import save
from mccad.revisions import Read, read
from mccad.synthesis import Synthesize, synthesize

BASE = Path(__file__).parent / "topology"


def build(name, job, dest):
    result = synthesize(job)
    attempts = []
    for row in result["attempts"]:
        checks = {e["metric"]: e["actual"] for e in row["verification"]}
        attempts.append(
            {
                "trial": row["id"],
                "profile": row["parameters"]["profile_sha256"],
                "mass_g": checks["solid_mass_g"],
                "displacement_mm": [v for k, v in checks.items() if k.endswith(".motion_mm")],
                "failed": row["failed"],
            }
        )
    print(
        name,
        result["outcome"],
        [(r["mass_g"], r["displacement_mm"], r["failed"]) for r in attempts],
        flush=True,
    )
    if result["outcome"] != "selected":
        raise ValueError(result["outcome"])
    manifest = result["bundle"]
    root = Path(os.environ["MCCAD_OUT"]) / "v2" / manifest["run"]
    archive = fixture(dest, root, name)
    shutil.copyfile(root / "assembly.step", dest / f"{name}.step")
    shutil.copyfile(root / "web.dxf", dest / f"{name}.dxf")
    revision = read(Read(project=job.project, revision=manifest["revision"]))
    if job.base != revision["parent"]:
        raise ValueError("wrong parent")
    return {
        "brief_sha256": result["brief_sha256"],
        "revision": manifest["revision"],
        "parent": job.base,
        "trial": result["selected"],
        "properties": manifest["topology"],
        "archive_sha256": archive,
        "mass_g": manifest["mass_g"],
        "solids": manifest["solids"],
        "screen_passed": result["screen"]["screen_passed"],
        "attempts": attempts,
    }


def rebuild(dest):
    dest.mkdir(exist_ok=True, parents=True)
    robot = Synthesize.model_validate_json((BASE / "robot.json").read_bytes())
    lab = Synthesize.model_validate_json((BASE / "lab.json").read_bytes())
    with TemporaryDirectory() as out, patch.dict(os.environ, MCCAD_OUT=out):
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(build, "robot", robot, dest)
            b = pool.submit(build, "lab", lab, dest)
            baseline = a.result()
            fixture_result = b.result()
        revised = robot.model_copy(
            update={
                "base": baseline["revision"],
                "requirement": robot.requirement.model_copy(update={"max_motion_mm": 0.02}),
            }
        )
        tight = build("precision", revised, dest)
        first = tight["attempts"][0]
        if first["trial"] != baseline["trial"] or "load_0.motion_mm" not in first["failed"]:
            raise ValueError("expected the earlier profile to exceed the new deflection limit")
        if tight["trial"] == baseline["trial"]:
            raise ValueError("reused failed design")
        save(
            dest, "comparison.json", {"robot": baseline, "lab": fixture_result, "precision": tight}
        )


if __name__ == "__main__":
    rebuild(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/topology"))

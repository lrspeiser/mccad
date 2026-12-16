"""Local application API. Return only small summaries over the wire."""

import hashlib
import json
import os
import subprocess
import sys
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .electronics import verify_nominal
from .study import BOARD, DIVIDERS, STOCK, Backend, Part, Study, screen


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    study: Study
    backend: Backend = "cpu"


class Build(Request):
    candidate_id: Annotated[str, Field(pattern="^[a-f0-9]{24}$")] | None = None
    verify_fea: bool = False
    verify_spice: bool = False


def catalog():
    return {
        "source": "demo only",
        "materials": STOCK,
        "resistor_pairs_ohm": DIVIDERS,
        "board": BOARD,
    }


def explore(request: Request):
    summary, front, _ = screen(request.study, request.backend)
    # Avoid overflowing agent contexts. The build bundle holds the full records.
    return {"summary": summary, "front": front[:25], "truncated": len(front) > 25}


PROJECT_ROOT = ContextVar("mccad_project_root", default=None)
INLINE_TRIAL = ContextVar("mccad_inline_trial", default=False)
WORKER_PROGRESS = ContextVar("mccad_worker_progress", default=None)


def worker_env():
    private = {"MCCAD_TOKEN", "MCCAD_PROJECTS", "MCCAD_TEAM", "MCCAD_TEAM_TOKEN_FILE"}
    return {
        key: value
        for key, value in os.environ.items()
        if key not in private and not key.startswith("MCCAD_MCMASTER_")
    } | {"MCCAD_OUT": str(outputs())}


def worker(name, root, *extra, timeout_s=None):
    if report := WORKER_PROGRESS.get():
        report(name, *extra)
    if INLINE_TRIAL.get() and not extra and not timeout_s:
        # Reuse OCCT only inside dedicated isolated study processes. A job
        # deadline or cancellation terminates their entire process group.
        if name == "solids":
            from .solids import produce

            return produce(root)
        if name == "stand_check":
            from .stand_check import verify

            return verify(root)
        if name == "model_view":
            from .model_view import generate

            return generate(root)
    timeout = timeout_s or (420 if name == "swerve_vendor" else 240 if name == "solids" else 120)
    if timeout_s is None and (Path(__file__).parent.parent / "components.json").exists():
        from .components import loader

        if loader and not loader.directory("geometry").is_dir():
            # Allow one cold download. Explicit study deadlines still win.
            timeout += 660
    try:
        proc = subprocess.run(
            [sys.executable, "-m", f"mccad.{name}", str(root), *extra],
            capture_output=True,
            check=False,
            text=True,
            timeout=timeout,
            env=worker_env(),
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{name} worker exceeded {timeout} seconds") from error
    if proc.returncode:
        error = proc.stderr.strip().splitlines()
        if name == "solids" and proc.returncode == 2 and error:
            raise ValueError(error[-1])
        raise RuntimeError(f"{name} worker failed: {error[-1] if error else proc.returncode}")
    return proc.stdout


def outputs():
    return PROJECT_ROOT.get() or Path(os.getenv("MCCAD_OUT", "out")).resolve()


def build(request: Build):
    summary, front, rows = screen(request.study, request.backend)
    row = summary["selected"]
    if request.candidate_id is not None:
        row = next((r for r in rows if r["id"] == request.candidate_id and not r["failed"]), None)
    if row is None:
        raise ValueError("no eligible candidate for these inputs")
    destination = outputs()
    destination.mkdir(parents=True, exist_ok=True)
    run = uuid4().hex
    with TemporaryDirectory(dir=destination) as temp:
        root = Path(temp)

        def save(name, data):
            (root / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")

        save("study.json", request.study.model_dump())
        save("candidate.json", row)
        save("summary.json", summary)
        save("front.json", front)
        save("catalog.json", catalog())
        with (root / "candidates.jsonl").open("w") as fp:
            for record in rows:
                fp.write(json.dumps(record, allow_nan=False) + "\n")
        worker("geometry", root)
        spice = None
        if request.verify_spice:
            spice = verify_nominal(root, Part(**row["part"]))
            save("spice.json", spice)
        check = None
        if request.verify_fea:
            coarse, fine = [json.loads(worker("fea", root, h)) for h in ("6", "4")]
            change = abs(coarse["tip_mm"] / fine["tip_mm"] - 1)
            check = {
                "coarse": coarse,
                "fine": fine,
                "relative_mesh_change": change,
                "within_2pct_mesh_target": change <= 0.02,
                "fine_within_tip_limit": fine["tip_mm"] <= request.study.max_tip_mm,
                "relative_to_beam": fine["tip_mm"] / row["metrics"]["tip_mm"] - 1,
            }
            save("fea.json", check)
        files = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(root.iterdir())}
        manifest = {
            "run": run,
            "study_sha256": summary["study_sha256"],
            "candidate_id": row["id"],
            "sha256": files,
            "fea": check,
            "spice": spice,
            "status": "exploratory",
            "readme": "No manufacturing release. See docs/demo.md for assumptions.",
        }
        save("manifest.json", manifest)
        root.rename(destination / run)
    return manifest

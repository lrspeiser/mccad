"""Prepare a private, single-provider replay. Copy only that solver's own submitted poses."""

import hashlib
import json
import os
import re
import shutil
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed(previous, root):
    from quality_trial import PROVIDERS

    root = root.resolve()
    previous = previous.resolve()
    if previous == root or previous in root.parents or root in previous.parents:
        raise ValueError("Use a fresh separate private directory")
    if (root / "runs").exists():
        raise ValueError("Seed before starting trials")
    for n in range(1, 6):
        name = f"T2-case{n:03d}"
        source = root / "staged" / name
        spec = json.loads((source / "inputs.json").read_bytes())
        for provider in PROVIDERS:
            old = previous / "runs" / name / provider
            assert all(sha(old / "source" / f) == h for f, h in spec["sha256"].items())
            target = root / "seeds" / name / provider
            target.mkdir(parents=True, exist_ok=False)
            shutil.copyfile(source / "CANARY.txt", target / "CANARY.txt")
            if not (old / "latest").exists():
                (target / "retry").touch()
                continue
            version = (old / "latest").read_text().strip()
            if not re.fullmatch(r"v[0-9]+", version):
                raise ValueError("Invalid saved version")
            assembly = old / version / "submission/assembly/instances.json"
            if assembly.is_symlink() or not assembly.resolve().is_relative_to(old):
                raise ValueError("Bad candidate path")
            rows = json.loads(assembly.read_bytes())
            # Reconstruct with the original supplied loose parts. Never copy code,
            # past commentary, grades, verified geometry or other providers' answers.
            for row in rows:
                if set(row) - {"part_id", "transform", "instance_id"}:
                    raise ValueError("Unexpected assembly metadata")
            shutil.copyfile(assembly, target / "proposal.json")
            (target / "sha256").write_text(sha(assembly))
    (root / "blind-review").touch()


def attach(src, folder, provider):
    root = folder.parents[2]
    if not (root / "blind-review").is_file():
        return ""
    seed = root / "seeds" / src.name / provider
    (folder / "verify").touch()
    if (seed / "retry").is_file():
        return "\nNo prior proposal exists. Start from scratch. Save a first complete placement early, before spending half the budget, even if uncertain. Then use the independent verification returned after each save and the drawing to correct it. A Python probe alone never exports. Prioritize a saved answer."
    candidate = seed / "proposal.json"
    assert sha(candidate) == (seed / "sha256").read_text()
    before = folder / "v00"
    submission = before / "submission"
    (submission / "assembly").mkdir(parents=True)
    shutil.copyfile(candidate, submission / "assembly/instances.json")
    shutil.copytree(folder / "source/step_files", submission / "parts")
    shutil.copyfile(candidate, folder / "work/proposal.json")
    (folder / "latest").write_text(before.name)
    return "\nYou are doing an independent correction pass on an existing proposal. The first drawing call includes geometric checks of the saved assembly. Read proposal.json in run_python for the current list of part_id, instance_id and transform. This is an untrusted proposal, NOT a reference. Test against the drawing and physical interfaces. Verify even if clearance looks fine. Check opposite ends and face direction for asymmetric components, mounting locations, repeated patterns, fasteners and hole alignment. Use labelled dimensions, detail crops and section views. Distinguish intentional interference and missing hardware from genuine faults. The scanner can miss issues or raise false alarms. Do not change parts on a guess. If supported by evidence, apply the minimal corrections and save with revision_note stating the identified issue and evidence, then recheck. Preserve good placements. If no defensible correction is found, explicitly retain the existing saved version with a short reason. Code for a revision can load proposal.json, adjust transforms, call tools.use_part for each part type and tools.submit_assembly(rows). Do not rely on previous probes or other files in a submitted program."


if __name__ == "__main__":
    import sys

    os.umask(0o077)
    seed(Path(sys.argv[1]), Path.cwd())

"""Server-local STEP installation and read-only access to hash-bound studies."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .api import outputs
from .packages import index_large_files, save, sha
from .revisions import Missing, sign
from .validation import Strict


class AssemblyReview(Strict):
    source: str = Field(
        pattern=r"^[a-f0-9]{64}$",
        description="SHA-256 of a STEP file installed by the server operator.",
    )
    variant: Literal["source", "mixtape-single"] = "source"
    prefix: str = Field(default="", pattern=r"^[a-zA-Z0-9.:_-]{0,70}$")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


def home(source):
    return outputs() / "assemblies" / source


def prepare(path, cache):
    from .exchange import audit, collect, read

    cache.mkdir(exist_ok=True)
    doc = read(path)
    defs, items = collect(doc, cache)
    audit(cache, defs, items)
    save(cache, "tree.json", {"source": sha(path), "definitions": defs, "instances": items})


def commit_assets(source, variant, stage):
    """Publish only enumerated exchange artifacts through the existing signed reader."""
    directory = outputs() / "v2"
    directory.mkdir(exist_ok=True, parents=True)
    run = uuid4().hex
    with TemporaryDirectory(dir=directory) as tmp:
        root = Path(tmp)
        names = ["source-check.json"]
        if variant == "source":
            names += ["original.glb", "tree.json"]
        else:
            names += [
                "single.glb",
                "single.step",
                "single.brep",
                "reopened.json",
                "delta.json",
                "single-tree.json",
                "changes.json",
                "flow.json",
            ]
            names += sorted(p.name for p in stage.glob("part-*.step"))
            names += [
                n
                for n in ("tray-motion.json", "slope-comparison.json", "open.xml", "closed.xml")
                if (stage / n).is_file()
            ]
        for n in names:
            shutil.copyfile(stage / n, root / n)
        if variant == "source":
            shutil.copyfile(home(source) / "source.step", root / "original.step")
            if sha(root / "original.step") != source:
                raise ValueError("reference changed")
        status = json.loads((root / "source-check.json").read_text())
        if status["source"] != source:
            raise ValueError("different source")
        if variant != "source":
            r = json.loads((root / "reopened.json").read_text())
            if sha(root / "single.step") != r["sha256"]:
                raise ValueError("STEP has changed")
            status["variant"] = {
                "readback_solids": r["solids"],
                "invalid": len(r["failed_ids"]),
                "max_bounds_error_mm": r["max_difference_mm"],
                "fit": json.loads((root / "changes.json").read_text())["fit"],
            }
        manifest = dict(
            run=run,
            status="review_only",
            source=source,
            variant=variant,
            summary=status,
            sha256={f.name: sha(f) for f in root.iterdir()},
            **index_large_files(root),
        )
        save(root, "manifest.json", manifest)
        handle = run + "." + sign(run + ":" + sha(root / "manifest.json"))
        root.rename(directory / run)
    base = home(source)
    ptr = base / f"{run}.tmp"
    ptr.write_text(handle)
    ptr.replace(base / (variant + ".handle"))
    return handle


def build(source, variant):
    from .assembly_assets import export

    cache = home(source) / "library"
    data = json.loads((cache / "tree.json").read_text())
    if data["source"] != source or sha(home(source) / "source.step") != source:
        raise ValueError("reference digest mismatch")
    with TemporaryDirectory(dir=home(source)) as tmp:
        root = Path(tmp)
        if variant == "mixtape-single":
            from .mixtape import produce

            produce(data, cache, root)
            from importlib.util import find_spec

            if find_spec("mujoco"):
                from .tray import compare

                compare(root, json.loads((root / "flow.json").read_text()))
        export(cache, root, data, variant != "source")
        return commit_assets(source, variant, root)


def review(req: AssemblyReview):
    from .packages import Artifact, artifact

    base = home(req.source)
    ptr = base / (req.variant + ".handle")
    if not (base / "source.handle").is_file():
        raise Missing("STEP is not installed")
    if not ptr.is_file() and req.variant == "mixtape-single":
        from .mixtape_pin import SOURCE

        if req.source != SOURCE:
            raise ValueError("no change recipe for this STEP")
        subprocess.run(
            [sys.executable, "-m", "mccad.imports", "--derive", req.source],
            check=True,
            timeout=1800,
            env={k: v for k, v in os.environ.items() if k != "MCCAD_TOKEN"},
            stdout=subprocess.DEVNULL,
        )
    handle = ptr.read_text()
    artifact(Artifact(handle=handle, name="manifest.json", limit=1))
    root = outputs() / "v2" / handle.split(".")[0]
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest["source"] != req.source or manifest["variant"] != req.variant:
        raise ValueError("mismatched package")
    tree = "tree.json" if req.variant == "source" else "single-tree.json"
    if sha(root / tree) != manifest["sha256"][tree]:
        raise ValueError("tree changed")
    data = json.loads((root / tree).read_text())
    rows = [p for p in data["instances"] if p["id"].startswith(req.prefix)]
    return {
        "handle": handle,
        "summary": manifest["summary"],
        "status": manifest["status"],
        "sha256": manifest["sha256"],
        "matches": len(rows),
        "items": [
            p | {"properties": data["definitions"][p["ref"]]}
            for p in rows[req.offset : req.offset + req.limit]
        ],
    }


def install(path):
    source = sha(path)
    base = home(source)
    base.parent.mkdir(exist_ok=True, parents=True)
    if not base.exists():
        with TemporaryDirectory(dir=base.parent) as tmp:
            temp = Path(tmp)
            shutil.copyfile(path, temp / "source.step")
            if sha(temp / "source.step") != source:
                raise ValueError("source changed")
            prepare(temp / "source.step", temp / "library")
            temp.rename(base)
    if not (base / "source.handle").exists():
        build(source, "source")
    return source


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--install", type=Path)
    choice.add_argument("--derive")
    args = p.parse_args()
    if args.install:
        print(install(args.install))
    else:
        req = AssemblyReview(source=args.derive, variant="mixtape-single")
        print(build(req.source, req.variant))

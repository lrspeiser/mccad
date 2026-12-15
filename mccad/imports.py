"""Server-local STEP installation and read-only access to hash-bound studies."""

import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .api import outputs, worker_env
from .packages import index_large_files, save, sha, verified_manifest
from .revisions import Missing, sign
from .validation import Strict


class AssemblyReview(Strict):
    source: str = Field(
        pattern=r"^[a-f0-9]{64}$",
        description="SHA-256 of an installed STEP, IGES or OpenCascade BREP source.",
    )
    variant: Literal["source", "mixtape-single"] = "source"
    prefix: str = Field(default="", pattern=r"^[a-zA-Z0-9.:_-]{0,70}$")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


def home(source):
    return outputs() / "assemblies" / source


def prepare(path, cache):
    from .exchange import audit, collect, collect_brep, read, source_info

    cache.mkdir(exist_ok=True)
    groups = {}
    info = {}
    empty = []
    if path.suffix == ".brep":
        info = source_info(path)
        defs, items = collect_brep(path, cache)
    else:
        doc = read(path, info)
        defs, items = collect(doc, cache, groups, empty=empty)
    audit(cache, defs, items)
    source = sha(path)
    save(cache, "source-info.json", info | {"sha256": source, "size": path.stat().st_size})
    save(
        cache,
        "tree.json",
        {
            "source": source,
            "definitions": defs,
            "instances": items,
            "groups": groups,
            "empty_products": empty,
        },
    )


def import_worker(*args):
    """Give each source parser a fresh kernel, including its XDE driver state."""
    # Complex robot assemblies can spend over 30 minutes validating individual
    # imported solids. Scale the preparation budget, keeping the smaller limit
    # for file inspection and routine parts.
    seconds = 1800
    if args[0] == "--prepare":
        seconds += min(3600, max(0, Path(args[1]).stat().st_size // (1024 * 1024) - 100) * 12)
    try:
        return subprocess.run(
            [sys.executable, "-m", "mccad.imports", *map(str, args)],
            check=True,
            timeout=seconds,
            env=worker_env(),
            capture_output=True,
            text=True,
        ).stdout
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"CAD import exceeded the {seconds} second worker time limit") from exc
    except subprocess.CalledProcessError as exc:
        lines = exc.stderr.strip().splitlines()
        message = lines[-1][:500] if lines else f"worker exited with code {exc.returncode}"
        raise ValueError(f"CAD import failed: {message}") from exc


def prepare_isolated(path, cache):
    import_worker("--prepare", path, cache)


def source_file(base):
    for suffix in ("step", "iges", "brep"):
        path = base / f"source.{suffix}"
        if path.is_file():
            return path
    raise Missing("CAD source is not installed")


@contextmanager
def install_lock(base):
    with (base.parent / (base.name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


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
            provenance = home(source) / "library" / "source-info.json"
            if provenance.is_file():
                shutil.copyfile(provenance, root / provenance.name)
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
            original = source_file(home(source))
            public = root / ("original" + original.suffix)
            shutil.copyfile(original, public)
            if sha(public) != source:
                raise ValueError("reference changed")
        status = json.loads((root / "source-check.json").read_text())
        if status["source"] != source:
            raise ValueError("different source")
        if variant == "source" and (root / "source-info.json").is_file():
            status["input"] = json.loads((root / "source-info.json").read_text())
        if variant != "source":
            r = json.loads((root / "reopened.json").read_text())
            if sha(root / "single.step") != r["sha256"]:
                raise ValueError("STEP has changed")
            status["variant"] = {
                "readback_solids": r["solids"],
                "invalid": len(r["failed_ids"]),
                "new_invalid": len(r["new_invalid_ids"]) if "new_invalid_ids" in r else None,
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
    if data["source"] != source or sha(source_file(home(source))) != source:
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
    from .step_instances import groups_for

    base = home(req.source)
    ptr = base / (req.variant + ".handle")
    if not (base / "source.handle").is_file():
        raise Missing("STEP is not installed")

    def registered():
        if not ptr.is_file():
            return None, None
        handle = ptr.read_text()
        _, manifest, _, _ = verified_manifest(handle)
        return handle, manifest

    def current(manifest):
        return (
            manifest is not None
            and manifest["summary"].get("variant", {}).get("new_invalid") is not None
        )

    handle, manifest = registered()
    if req.variant == "mixtape-single" and not current(manifest):
        from .mixtape_pin import SOURCE

        if req.source != SOURCE:
            raise ValueError("no change recipe for this STEP")
        with install_lock(base):
            handle, manifest = registered()
            if not current(manifest):
                subprocess.run(
                    [sys.executable, "-m", "mccad.imports", "--derive", req.source],
                    check=True,
                    timeout=1800,
                    env=worker_env(),
                    stdout=subprocess.DEVNULL,
                )
                handle, manifest = registered()
    root = outputs() / "v2" / handle.split(".")[0]
    if manifest["source"] != req.source or manifest["variant"] != req.variant:
        raise ValueError("mismatched package")
    tree = "tree.json" if req.variant == "source" else "single-tree.json"
    if sha(root / tree) != manifest["sha256"][tree]:
        raise ValueError("tree changed")
    data = json.loads((root / tree).read_text())
    rows = [p for p in data["instances"] if p["id"].startswith(req.prefix)]
    groups = [
        {"id": key, **value}
        for key, value in groups_for(data).items()
        if key.startswith(req.prefix.removesuffix("."))
    ]
    return {
        "handle": handle,
        "summary": manifest["summary"],
        "status": manifest["status"],
        "sha256": manifest["sha256"],
        "matches": len(rows),
        "group_count": len(groups),
        "groups": groups[req.offset : req.offset + req.limit],
        "items": [
            p | {"properties": data["definitions"][p["ref"]]}
            for p in rows[req.offset : req.offset + req.limit]
        ],
    }


def max_import_bytes():
    return int(os.getenv("MCCAD_MAX_IMPORT_BYTES", str(512 * 1024 * 1024)))


def import_info(base):
    record = base / "library" / "source-info.json"
    if record.is_file():
        return json.loads(record.read_text())
    # Historical imports can predate unit metadata. Inspect their retained bytes.
    path = source_file(base)
    return json.loads(import_worker("--info", path)) | {
        "sha256": sha(path),
        "size": path.stat().st_size,
    }


def check_unit(info, unit):
    if unit is None:
        return
    actual = ["mm"] if info["unit_basis"] == "assumed_mm" else info["source_units"]
    if actual != [unit]:
        raise ValueError(
            f"CAD_UNIT_MISMATCH: expected {unit}, source units are {actual or 'unknown'}"
        )


def install(path, *, expected_sha=None, expected_unit=None, publish_review=True):
    suffix = {".stp": ".step", ".igs": ".iges", ".brp": ".brep"}.get(
        path.suffix.lower(), path.suffix.lower()
    )
    if suffix not in {".step", ".iges", ".brep"}:
        raise ValueError("Install a STEP, IGES or OpenCascade BREP file")
    if not 0 < path.stat().st_size <= max_import_bytes():
        raise ValueError("CAD input is empty or exceeds the configured import size limit")
    source = sha(path)
    if expected_sha is not None and source != expected_sha:
        raise ValueError("CAD source digest differs from the registered upload")
    base = home(source)
    base.parent.mkdir(exist_ok=True, parents=True)
    with install_lock(base):
        if not base.exists():
            with TemporaryDirectory(dir=base.parent) as tmp:
                temp = Path(tmp)
                local = temp / ("source" + suffix)
                shutil.copyfile(path, local)
                if sha(local) != source:
                    raise ValueError("source changed")
                prepare_isolated(local, temp / "library")
                check_unit(import_info(temp), expected_unit)
                temp.rename(base)
        else:
            if source_file(base).suffix != suffix:
                raise ValueError("CAD source is already installed under a different format")
            if expected_unit is not None:
                check_unit(import_info(base), expected_unit)
        if publish_review and not (base / "source.handle").exists():
            build(source, "source")
    return source


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--install", type=Path)
    choice.add_argument("--derive")
    choice.add_argument("--prepare", nargs=2, type=Path, help=argparse.SUPPRESS)
    choice.add_argument("--info", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.install:
        print(install(args.install))
    elif args.prepare:
        prepare(*args.prepare)
    elif args.info:
        from .exchange import source_info

        print(json.dumps(source_info(args.info)))
    else:
        req = AssemblyReview(source=args.derive, variant="mixtape-single")
        print(build(req.source, req.variant))

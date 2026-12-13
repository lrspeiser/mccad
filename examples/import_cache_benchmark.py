"""Measure a cold install, warm reuse, and a valid header-only cache invalidation."""

import argparse
import json
import os
import re
import resource
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from mccad.packages import sha


def header_revision(source, target):
    with source.open("rb") as inp, target.open("wb") as out:
        header = inp.read(32_768)
        match = re.search(rb"FILE_NAME\(\s*'[^']*'", header)
        if not match or b"ENDSEC;" not in header:
            raise ValueError("cannot locate the STEP header")
        end = match.end() - 1
        out.write(header[:end] + b" cache comparison" + header[end:])
        shutil.copyfileobj(inp, out)


def sample(source, cache):
    start = perf_counter()
    result = subprocess.run(
        [sys.executable, "-m", "examples.import_cache_benchmark", "--sample", str(source)],
        env=os.environ | {"MCCAD_OUT": str(cache)},
        capture_output=True,
        text=True,
        check=True,
        timeout=2400,
    )
    report = json.loads(result.stdout.strip().splitlines()[-1])
    report["process_wall_s"] = perf_counter() - start
    return report


def compare(source, work):
    if source.suffix.lower() not in {".step", ".stp"}:
        raise ValueError("choose a STEP fixture")
    with TemporaryDirectory(dir=work) as temporary:
        root = Path(temporary)
        changed = root / "header-changed.step"
        header_revision(source, changed)
        cold = sample(source, root)
        warm = [sample(source, root) for _ in range(3)]
        if any(
            value["source"] != cold["source"]
            or value["published_glb"] != cold["published_glb"]
            or value["handle"] != cold["handle"]
            for value in warm
        ):
            raise ValueError("repeated install did not reuse the same bundle")
        invalidated = sample(changed, root)
        if invalidated["source"] == cold["source"] or invalidated["handle"] == cold["handle"]:
            raise ValueError("changed source bytes reused an old cache")
        if any(
            cold[key] != invalidated[key]
            for key in ("placements", "definitions", "published_glb", "geometry_cache")
        ):
            raise ValueError("header-only input unexpectedly changed geometry or display")
        for value in [cold, invalidated, *warm]:
            value.pop("handle")
        return {
            "fixture": source.name,
            "input_bytes": source.stat().st_size,
            "cold": cold,
            "warm": warm,
            "header_invalidated": invalidated,
            "platform": sys.platform,
            "cache_invalidation": "One file-name change makes a new digest and rebuilds the complete cache. Warm installs use the existing digest and bundle.",
            "memory": "Separate process peak RSS for the calling process and its largest CAD child.",
        }


def run_sample(source):
    from mccad.imports import AssemblyReview, home, install, review
    from mccad.study import digest

    start = perf_counter()
    key = install(source)
    elapsed = perf_counter() - start
    bundle = review(AssemblyReview(source=key, limit=1))
    library = home(key) / "library"
    tree = json.loads((library / "tree.json").read_text())
    scale = 1 if sys.platform == "darwin" else 1024
    return {
        "source": key,
        "install_wall_s": elapsed,
        "handle": bundle["handle"],
        "placements": bundle["matches"],
        "definitions": len(tree["definitions"]),
        "cache_bytes": sum(p.stat().st_size for p in library.iterdir() if p.is_file()),
        "published_glb": bundle["sha256"]["original.glb"],
        "geometry_cache": digest({p.name: sha(p) for p in sorted(library.glob("*.bin"))}),
        "self_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale,
        "child_peak_rss_bytes": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * scale,
    }


if __name__ == "__main__":
    flags = argparse.ArgumentParser()
    flags.add_argument("source", type=Path)
    flags.add_argument("--sample", action="store_true")
    flags.add_argument("--work", type=Path)
    flags.add_argument("--output", type=Path)
    args = flags.parse_args()
    if args.sample:
        print(json.dumps(run_sample(args.source.resolve())))
    else:
        if not args.output:
            flags.error("--output is required")
        result = compare(args.source.resolve(), args.work)
        args.output.write_text(json.dumps(result, indent=2) + "\n")

"""CLI and desktop entry point for Outpace KitBot studies."""

import argparse
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from .providers import MODELS, record_manual, run
from .trials import CANDIDATES, DATA, ROOT, evaluate, prompt, search


def compare(folder, sample=False):
    result = {}
    for case in CANDIDATES:
        row = {"prompt": prompt(case), "mccad": search(case)}
        for vendor in MODELS:
            path = folder / f"{vendor}-{case}.json"
            recorded = not path.is_file()
            if recorded and sample:
                path = ROOT / "sample" / path.name
            if path.is_file():
                raw = json.loads(path.read_text())
                record = {
                    key: raw[key]
                    for key in ("model", "seconds", "mode", "utc", "response", "prompt_sha256")
                }
                row[vendor] = evaluate(case, record, row["mccad"]) | {"sample": recorded}
        result[case] = row
    return result


def write_report(folder, report):
    images = {
        k.stem: base64.b64encode(k.read_bytes()).decode() for k in (ROOT / "assets").glob("*.png")
    }
    data = {
        "run": report,
        "images": images,
        "count": DATA["conflicts"]["0"][0],
        "hashes": [DATA["kit"], DATA["donor"]],
    }
    template = (ROOT / "viewer.html").read_text()
    (folder / "index.html").write_text(
        template.replace("__PAYLOAD__", json.dumps(data, allow_nan=False).replace("<", r"\u003c"))
    )
    (folder / "results.json").write_text(
        json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False)
    )
    for case in CANDIDATES:
        (folder / f"{case}.txt").write_text(prompt(case))


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", type=Path, default=Path(os.getenv("MCCAD_OUT", "out")) / "KitBot")
    a.add_argument(
        "--sample", action="store_true", help="Fill empty lanes with clearly labeled recordings"
    )
    a.add_argument("--live", choices=["gpt", "claude", "both"])
    a.add_argument("--case", choices=CANDIDATES)
    a.add_argument("--prompt", choices=CANDIDATES)
    a.add_argument(
        "--record", choices=list(MODELS), help="Read one manually timed response from stdin"
    )
    a.add_argument("--model")
    a.add_argument("--seconds", type=float)
    a.add_argument(
        "--step", action="store_true", help="Write and reopen passing concept STEP files"
    )
    a.add_argument("--import-first", action="store_true", help="Download and inventory FIRST STEP")
    a.add_argument("--source", type=Path, help="Use a local copy of the pinned FIRST STEP")
    a.add_argument(
        "--measure",
        action="store_true",
        help="Recompute from FIRST and the installed team 2046 assembly",
    )
    a.add_argument("--render", action="store_true", help="Regenerate the CAD images")
    args = a.parse_args()
    if args.prompt:
        print(prompt(args.prompt), end="")
        return
    folder = args.out
    folder.mkdir(parents=True, exist_ok=True)
    if args.import_first or args.measure or args.render:
        from .source import acquire, inventory, measure

        path = acquire(folder, args.source)
        if args.import_first:
            print(inventory(path, folder / "inventory.json"), "occurrences")
        if args.measure:
            measure(path, folder / "measurements.json")
            if json.loads((folder / "measurements.json").read_text()) != DATA:
                raise ValueError(
                    "Measurements differ from the frozen fixture. Review before using this revision."
                )
        if args.render:
            from .views import render

            render(path, folder / "assets")
    if args.record:
        if not all([args.model, args.seconds, args.case]):
            a.error("Specify --model, --seconds and --case")
        record_manual(
            folder, args.case, args.record, args.model, args.seconds, sys.stdin.read(20001)
        )
    errors = []
    if args.live:
        for vendor in list(MODELS) if args.live == "both" else [args.live]:
            try:
                run(vendor, folder, [args.case] if args.case else CANDIDATES)
            except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
                errors.append(
                    f"{vendor} failed ({type(e).__name__}). Check model access and sign-in or record a web run."
                )
    report = compare(folder, args.sample)
    if args.step:
        from .cad import export

        export(report, folder)
    write_report(folder, report)
    print(folder / "index.html")
    if errors:
        sys.exit(" ".join(errors))


if __name__ == "__main__":
    main()

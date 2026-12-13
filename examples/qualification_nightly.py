"""Replay the private full-size STEP without retaining large transient bundles."""

import argparse
import fcntl
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from mccad.imports import build
from mccad.mixtape_pin import SOURCE
from mccad.packages import sha


def nightly(installed, reports):
    reports.mkdir(parents=True, exist_ok=True)
    with (reports / "nightly.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        timestamp = datetime.now(UTC).isoformat()
        result = {"time": timestamp, "source": SOURCE, "status": "failed"}
        tmp = reports / "latest.tmp"
        previous = os.environ.get("MCCAD_OUT")
        try:
            source = installed / "source.step"
            if sha(source) != SOURCE:
                raise ValueError("private source digest mismatch")
            with TemporaryDirectory(dir=reports) as selected:
                os.environ["MCCAD_OUT"] = selected
                base = Path(selected) / "assemblies" / SOURCE
                base.mkdir(parents=True)
                os.link(source, base / "source.step")
                shutil.copytree(installed / "library", base / "library", copy_function=os.link)
                handle = build(SOURCE, "mixtape-single")
                directory = Path(selected) / "v2" / handle.split(".")[0]
                verification = json.loads((directory / "reopened.json").read_text())
                result.update(
                    {
                        "status": "passed"
                        if not verification["new_invalid_ids"]
                        and not verification["new_placed_invalid"]
                        else "failed",
                        "placements": verification["placements"],
                        "solid_count": verification["solids"],
                        "new_invalid_ids": verification["new_invalid_ids"],
                        "new_placed_invalid": verification["new_placed_invalid"],
                        "sha256": verification["sha256"],
                        "scope": "Private digital STEP regression. Physical qualification is evaluated separately.",
                    }
                )
        except (OSError, ValueError, RuntimeError) as exc:
            result["error"] = str(exc)
            raise
        finally:
            if previous is None:
                os.environ.pop("MCCAD_OUT", None)
            else:
                os.environ["MCCAD_OUT"] = previous
            tmp.write_text(json.dumps(result, indent=2) + "\n")
            tmp.replace(reports / "latest.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("installed", type=Path)
    cli.add_argument("reports", type=Path)
    args = cli.parse_args()
    nightly(args.installed, args.reports)

"""Run the public synthesis briefs and write portable examples without local access handles."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from mccad.packages import save, sha
from mccad.synthesis import Synthesize, synthesize

BASE = Path(__file__).parent / "synthesis"


def rebuild(destination):
    summary = {}
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp, patch.dict(os.environ, MCCAD_OUT=temp):
        for name in ("support", "housing-tight", "housing", "robot", "lab", "compute"):
            request = Synthesize.model_validate_json((BASE / f"{name}.json").read_bytes())
            result = synthesize(request)
            bundle = result["bundle"]
            screen = result["screen"]
            entry = summary[name] = {
                "outcome": result["outcome"],
                "brief_sha256": result["brief_sha256"],
                "evaluated": screen["evaluated"],
                "screen_passed": screen["screen_passed"],
                "attempts": len(result["attempts"]),
            }
            if name == "housing-tight":
                if result["outcome"] != "no_screen_match":
                    raise RuntimeError("expected tight height constraint to fail")
                save(destination, "no-match.json", result)
                continue
            if not bundle:
                raise RuntimeError(f"{name} returned {result['outcome']}")
            root = Path(temp) / "v2" / bundle["run"]
            path = destination / f"{name}.zip"
            with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
                for file in sorted(root.iterdir()):
                    if file.name != "manifest.json" and sha(file) != bundle["sha256"][file.name]:
                        raise RuntimeError(f"modified artifact {file.name}")
                    archive.write(file, file.name)
                    if file.name in ("layout.svg", "buy.csv"):
                        (destination / f"{name}-{file.name}").write_bytes(file.read_bytes())
            entry.update(
                mass_g=bundle["mass_g"],
                solids=bundle["solids"],
                archive_sha256=sha(path),
                candidate=result["selected"],
            )
            if (root / "layout.json").exists():
                layout = json.loads((root / "layout.json").read_text())
                entry.update(
                    {
                        k: layout[k]
                        for k in ("width_mm", "depth_mm", "cut_plan", "purchase_usd_cents")
                    }
                )
            if name == "support":
                entry["trials"] = [
                    {
                        "id": r["id"],
                        "failed": r["failed"],
                        **{
                            c["metric"]: c["actual"] for c in r["screen_checks"] + r["verification"]
                        },
                    }
                    for r in result["attempts"]
                ]
            if name == "housing":
                entry.update(bundle["spice"])
            print(name, entry["screen_passed"], entry["attempts"], entry["mass_g"], flush=True)
    save(destination, "results.json", summary)


if __name__ == "__main__":
    rebuild(Path("out/synthesis-examples"))

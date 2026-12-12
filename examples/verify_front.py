"""Build each feasible frontier point and verify it at two mesh sizes.
Each build uses independent, bounded subprocesses. JSON goes to stdout.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mccad.api import Build, build
from mccad.study import Study, screen


def verify(study, row):
    result = build(Build(study=study, candidate_id=row["id"], verify_fea=True))
    return {
        "id": row["id"],
        "family": row["part"]["family"],
        "mass_g": row["metrics"]["mass_g"],
        "beam_tip_mm": row["metrics"]["tip_mm"],
        "step_sha256": result["sha256"]["carrier.step"],
        **result["fea"],
    }


def main():
    study = Study.model_validate_json((Path(__file__).parent / "carrier.json").read_text())
    _, front, _ = screen(study)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda row: verify(study, row), front))
    print(json.dumps(rows, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

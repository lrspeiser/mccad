"""Audit the registered Mixtape geometry in an isolated process."""

import argparse
import json
from pathlib import Path

from mccad.geometry_audit import report
from mccad.packages import save

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tree = json.loads((args.cache / "tree.json").read_text())
    data = report(args.cache, tree)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    save(args.output.parent, args.output.name, data)
    print(
        len(data["definitions"]),
        data["invalid_placements"],
        len(data["ineligible_for_solid_mass_or_collision_signoff"]),
    )

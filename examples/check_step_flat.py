"""Cross-check an exported STEP through OCCT's flattened transfer path."""

import argparse
import json
from pathlib import Path

from mccad.exchange import verify_step

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    data = json.loads(options.tree.read_text())
    items = [row for row in data["instances"] if data["definitions"][row["ref"]]["kind"] == "Solid"]
    report = verify_step(options.file, [row["bounds"] for row in items])
    report["failed_ids"] = sorted(items[i]["id"] for i in report.pop("matched_indices"))
    options.output.write_text(json.dumps(report, indent=2) + "\n")

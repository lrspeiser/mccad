"""Read back KiCad's metric, absolute Gerber and Excellon review outputs."""

import json
import re
from collections import Counter

from .packages import save, sha


def line_key(a, b, width):
    def coord(point):
        return round(point[0] * 1e6), round(point[1] * 1e6)

    return (*sorted([coord(a), coord(b)]), round(width * 1e6))


def copper(text):
    """Read straight circular-aperture strokes in the exported KiCad 4.6 subset."""
    if "%FSLAX46Y46*%" not in text or "%MOMM*%" not in text:
        return None
    sizes = {}
    point = aperture = None
    rows = Counter()
    for row in text.splitlines():
        if m := re.fullmatch(r"%ADD(\d+)C,([0-9.]+)\*%", row):
            sizes[m[1]] = float(m[2])
        elif m := re.fullmatch(r"D(\d+)\*", row):
            aperture = m[1]
        elif m := re.fullmatch(r"X(-?\d+)Y(-?\d+)D0([123])\*", row):
            end = (int(m[1]) / 1e6, -int(m[2]) / 1e6)
            if m[3] == "1" and aperture in sizes and point:
                rows[line_key(point, end, sizes[aperture])] += 1
            point = end
        elif row.startswith(("G02", "G03", "G36", "G37", "%SR")):
            return None
    return rows


def holes(text):
    if (
        not text.startswith("M48")
        or "METRIC" not in text
        or "G90" not in text
        or "G85" in text
        or "G00" in text
    ):
        return None
    sizes = {}
    selected = None
    found = Counter()
    for line in text.splitlines():
        if match := re.fullmatch(r"T(\d+)C([0-9.]+)", line):
            sizes[match[1]] = float(match[2])
        elif match := re.fullmatch(r"T(\d+)", line):
            selected = match[1]
        elif match := re.fullmatch(r"X(-?[0-9.]+)Y(-?[0-9.]+)", line):
            if selected not in sizes:
                return None
            found[
                (round(float(match[1]), 3), round(-float(match[2]), 3), round(sizes[selected], 3))
            ] += 1
        elif line.startswith(("X", "Y")):
            return None
    return found


def verify(root, files, board):
    """Fix references after bundle renaming. Check round drills and straight copper against board geometry."""
    jobs = [name for name in files if name.endswith(".gbrjob")]
    gerbers = {name for name in files if name.endswith(".gbr")}
    if len(jobs) != 1:
        raise ValueError("Expected one KiCad fabrication job")
    job = json.loads((root / jobs[0]).read_text())
    refs = set()
    for layer in job["FilesAttributes"]:
        new = "fab-" + layer["Path"].lower()
        if new not in gerbers or new in refs:
            raise ValueError("Fabrication job references a duplicate or missing layer")
        refs.add(new)
        layer["Path"] = new
    if gerbers != refs:
        raise ValueError("Missing layer in fabrication job")
    save(root, jobs[0], job)
    observed = Counter()
    checked = {}
    unsupported = False
    for name in files:
        text = (root / name).read_text().strip()
        if name in gerbers and not text.endswith("M02*"):
            raise ValueError("Missing Gerber end marker")
        if name.endswith(".drl"):
            if not text.endswith("M30"):
                raise ValueError("Missing drill end marker")
            hits = holes(text)
            if hits is None:
                unsupported = True
            else:
                observed.update(hits)
    if any(len(d["size_mm"]) != 1 for d in board["drills"]):
        unsupported = True
    drills = Counter(
        (round(d["at_mm"][0], 3), round(d["at_mm"][1], 3), round(d["size_mm"][0], 3))
        for d in board["drills"]
    )
    match = drills == observed
    for name, layer in [("fab-board-f_cu.gbr", "F.Cu"), ("fab-board-b_cu.gbr", "B.Cu")]:
        wanted = Counter(
            line_key(t["start"], t["end"], t["width_mm"])
            for t in board["segments"]
            if t["layer"] == layer
        )
        actual = copper((root / name).read_text()) if name in gerbers else None
        if actual is None:
            unsupported = True
            continue
        checked[layer] = {"required": wanted.total(), "missing": (wanted - actual).total()}
    status = (
        "unsupported"
        if unsupported
        else "issues"
        if not match or any(r["missing"] for r in checked.values())
        else "checked_subset"
    )
    return {
        "status": status,
        "layers": len(gerbers),
        "round_drills": observed.total(),
        "drills_match": match if not unsupported else None,
        "straight_segments": checked,
        "sha256": {name: sha(root / name) for name in files},
        "scope": "Job references, file endings, round drill positions and diameters (0.001 mm grid), and presence of straight copper strokes by width and endpoints. Other copper, masks, plating, stackup and fabrication tolerances require review.",
    }

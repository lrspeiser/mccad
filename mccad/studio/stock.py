"""Cache immutable STEP occurrences in a local study, preserving their placement and identity."""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from ..kitbot.source import SHA

REV = "11f8381810846a2e52a23dbbe07f8271b314967624eee53f56e59a3ece05c75e"
REV_URL = "https://www.revrobotics.com/content/cad/REV-21-3005.STEP"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(folder, name, supplied=None):
    import cadquery as cq

    from .. import wcp
    from ..exchange import components, read, transform
    from ..kitbot.source import acquire
    from ..solids import extents
    from ..swerve_stock import catalog

    directory = folder / name
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "source.step"
    expected = {
        "kitbot": SHA,
        "rev": REV,
        "x2": catalog("x2")["sha256"],
        "x2i": catalog("x2i")["sha256"],
    }[name]
    if (directory / "index.json").exists() and (directory / "geometry.bin").exists():
        index = json.loads((directory / "index.json").read_text())
        if (
            index["sha256"] == expected
            and digest(directory / "geometry.bin") == index["geometry_sha256"]
        ):
            return index
    if supplied:
        source = Path(supplied)
    elif name == "kitbot":
        source = acquire(directory)
    elif name == "rev":
        if not source.exists():
            with tempfile.TemporaryDirectory(dir=directory) as workdir:
                tmp = Path(workdir) / "download.step"
                subprocess.run(
                    [
                        "curl",
                        "-q",
                        "--proto",
                        "=https",
                        "--max-time",
                        "300",
                        "--max-filesize",
                        "115000000",
                        "-fsSL",
                        REV_URL,
                        "-o",
                        str(tmp),
                    ],
                    check=True,
                )
                if digest(tmp) != expected:
                    raise ValueError("Vendor CAD changed")
                tmp.replace(source)
    else:
        source = wcp.cache(name)
        if not source.exists():
            source = wcp.install(module=name)
    if digest(source) != expected:
        raise ValueError("STEP revision mismatch")
    doc = read(source)
    rows = []
    parts = []
    for key, ref, names, loc, shape in components(doc):
        solid = shape.located(loc)
        if not solid.Vertices():
            continue
        rows.append(
            {
                "id": key,
                "ref": ref,
                "name": names[-1],
                "parents": names[:-1],
                "matrix": transform(loc),
                "box": [round(x, 5) for x in extents(solid)],
            }
        )
        parts.append(solid)
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        tmp = Path(scratch) / "geometry.bin"
        cq.Compound.makeCompound(parts).exportBin(str(tmp))
        tmp.replace(directory / tmp.name)
        result = {
            "sha256": expected,
            "geometry_sha256": digest(directory / tmp.name),
            "items": rows,
        }
        index = Path(scratch) / "index.json"
        index.write_text(json.dumps(result))
        index.replace(directory / index.name)
    return result


def solids(name, index):
    import cadquery as cq

    from .session import root

    path = root() / "assets" / name / "geometry.bin"
    if digest(path) != index["geometry_sha256"]:
        raise ValueError("Source geometry changed")
    pieces = list(cq.Shape.importBin(str(path)))
    if len(pieces) != len(index["items"]):
        raise ValueError("Occurrence count changed")
    return pieces

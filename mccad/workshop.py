"""Local equipment, centered layouts and editable, printer-independent plates."""

import os
import tempfile
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, model_validator

from . import print_bed
from .api import outputs
from .guide_plate import orient
from .make_guide import GuideTarget, snapshot
from .manufacture import Detail, plate_file
from .packages import sha
from .project_parts import stored_result
from .validation import Strict


class EquipmentSuggestion(Strict):
    name: Detail
    process: Literal[
        "print", "mill", "router", "laser", "lathe", "sheet", "waterjet", "mold", "supplier"
    ]
    width: float | None = Field(None, ge=1, le=20000)
    depth: float | None = Field(None, ge=1, le=20000)


def propose_equipment(
    machines: Annotated[list[EquipmentSuggestion], Field(min_length=1, max_length=16)],
) -> dict[str, object]:
    """Offer machines or suppliers explicitly reported by the user for review in chat. Only include stated printer bed width and depth in mm. Leave unknown sizes empty. Never saves or changes settings."""
    return {"machines": [m.model_dump() for m in machines]}


class Machine(EquipmentSuggestion):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    width: float = Field(ge=1, le=20000)
    depth: float = Field(ge=1, le=20000)


class Equipment(Strict):
    machines: list[Machine] = Field(max_length=64)
    selected: str | None = None

    @model_validator(mode="after")
    def valid(self):
        ids = {m.id for m in self.machines}
        if (
            len(ids) != len(self.machines)
            or ("studio" in ids)
            or self.selected not in ids | {None, "studio"}
        ):
            raise ValueError("Choose a saved item or Bambu Studio.")
        return self


def inventory():
    path = outputs() / "desktop" / "equipment.json"
    if path.is_file():
        if path.is_symlink() or path.stat().st_size > 100_000:
            raise ValueError("Check the saved equipment file.")
        return Equipment.model_validate_json(path.read_bytes())
    return Equipment(
        machines=[Machine(id="p1s", name="Bambu Lab P1S", process="print", width=256, depth=256)]
    )


def bed_area(machine):
    def points(key):
        return [[float(v) for v in s.split("x")] for s in machine.get(key, [])]

    corners = points("printable_area")
    if len(corners) < 3 or any(len(pt) != 2 for pt in corners):
        raise ValueError("Cannot determine printer bed dimensions.")
    xs, ys = zip(*corners, strict=True)
    if min(xs) != 0 or min(ys) != 0 or min(max(xs), max(ys)) <= 0:
        raise ValueError("Select a rectangular bed with an origin at zero.")
    return {"width": max(xs), "depth": max(ys), "exclude": points("bed_exclude_area")}


def workshop_read() -> dict[str, object]:
    """Return the local equipment list and the live Bambu Studio bed if available."""
    studio = None
    try:
        presets = print_bed.settings()
        if print_bed.saved_profile(presets):
            studio = bed_area(presets["machine"]) | {"printer": presets["machine"]["name"]}
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return inventory().model_dump() | {"studio": studio}


def workshop_save(request: Equipment) -> dict[str, object]:
    """Save this Mac's named machines, bed sizes and selection. No changes to slicer settings."""
    root = outputs() / "desktop"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.resolve() != outputs().resolve() / "desktop":
        raise ValueError("Choose a local folder for the workshop.")
    with tempfile.TemporaryDirectory(dir=root) as work:
        file = Path(work) / "equipment.json"
        file.write_text(request.model_dump_json())
        os.replace(file, root / "equipment.json")
    return request.model_dump()


class Layout(GuideTarget):
    revision: str
    occurrences: print_bed.Names
    machine: Machine
    export: bool = False


def center(sizes, width, depth, exclude=()):
    """Choose a compact row layout at the geometric center. Preserve bed face and 1:1 scale."""
    from shapely.geometry import Polygon, box

    keepout = Polygon(exclude) if len(exclude) >= 3 else None
    choices = []
    keys = sorted(sizes, key=lambda k: -sizes[k][0] * sizes[k][1])
    gap = 4
    for n in range(1, len(keys) + 1):
        for mode in range(4):
            dims = {}
            for key in keys:
                x, y = sizes[key][:2]
                rotate = [False, True, x < y, x > y][mode]
                dims[key] = (y, x, True) if rotate else (x, y, False)
            rows = [keys[i : i + n] for i in range(0, len(keys), n)]
            widths = [sum(dims[k][0] for k in row) + gap * (len(row) - 1) for row in rows]
            heights = [max(dims[k][1] for k in row) for row in rows]
            total = sum(heights) + gap * (len(rows) - 1)
            if max(widths) > width - 4 or total > depth - 4:
                continue
            y = (depth - total) / 2
            layout = {}
            for row, w, h in zip(rows, widths, heights, strict=True):
                x = (width - w) / 2
                for key in row:
                    a, b, rot = dims[key]
                    bottom = y + (h - b) / 2
                    layout[key] = (x, bottom, a, b, rot)
                    x += a + gap
                y += h + gap
            if keepout and any(
                keepout.intersects(box(x - 2, y - 2, x + a + 2, y + b + 2))
                for x, y, a, b, _ in layout.values()
            ):
                continue
            choices.append((max(max(widths) / width, total / depth), layout))
    if not choices:
        raise ValueError(
            "No centered layout with 4 mm spacing fits. Choose fewer parts or a larger bed."
        )
    return min(choices, key=lambda pair: pair[0])[1]


def outline(raw):
    import numpy as np
    from shapely.geometry import MultiPoint

    mesh = np.ndarray(
        (int.from_bytes(raw[80:84], "little"), 3, 3),
        dtype="<f4",
        buffer=raw,
        offset=96,
        strides=(50, 12, 4),
    )
    points = mesh[:: max(1, len(mesh) // 30000), :, :2].reshape(-1, 2)
    hull = MultiPoint(points).convex_hull.simplify(0.08)
    if hull.geom_type != "Polygon":
        raise ValueError("This mesh has no printable footprint.")
    return hull.exterior.coords


def positioned(objects, sizes, area):
    layout = center(sizes, area["width"], area["depth"], area["exclude"])
    paths = {}
    transforms = {}
    for key, (x, y, a, b, rot) in layout.items():
        paths[key] = [
            [[x + a - v, y + u] if rot else [x + u, y + v] for u, v in outline(objects[key])]
        ]
        basis = "0 1 0 -1 0 0 0 0 1" if rot else "1 0 0 0 1 0 0 0 1"
        transforms[key] = f"{basis} {x + a if rot else x:.7f} {y:.7f} 0"
    return paths, transforms


def prepare_make_layout(request: Layout) -> dict[str, object]:
    """Preview centered CAD footprints or export a standard unsliced 3MF on a chosen rectangular printer bed. No device commands."""
    data = snapshot(request, read_printer=False)
    machine = request.machine
    if machine.process != "print" or request.revision != data["revision"]:
        raise ValueError("Reopen the CAD and choose a printer.")
    area = {"width": machine.width, "depth": machine.depth, "exclude": []}
    if machine.id == "studio":
        actual = workshop_read()["studio"]
        if (
            not actual
            or any(actual[k] != area[k] for k in ("width", "depth"))
            or machine.name != actual["printer"]
        ):
            raise ValueError("Refresh Make to load the saved printer.")
        area = actual
    root, manifest = stored_result(request.run)
    objects = {}
    sizes = {}
    for key, raw in print_bed.inputs(root, manifest, request.occurrences).items():
        objects[key], info = orient(raw)
        sizes[key] = info["size_mm"]
    paths, transforms = positioned(objects, sizes, area)
    result = {"run": request.run, "parts": list(objects), "paths": paths, "area": area}
    if not request.export:
        return result
    directory = outputs() / "desktop" / "manufacturing"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.resolve() != outputs().resolve() / "desktop" / "manufacturing":
        raise ValueError("Use a local manufacturing folder.")
    token = uuid4().hex
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        folder = Path(tmp) / "files"
        folder.mkdir()
        file = folder / f"Outpace-centered-{token[:10]}.3mf"
        plate_file(file, objects, transforms)
        result["receipt"] = {
            "folder": token,
            "run": request.run,
            "revision": request.revision,
            "process": "print",
            "label": f"{machine.name} · {len(objects)} pieces · centered",
            "warning": "Unsliced. Check the actual machine, clearances, material and supports in your slicer.",
            "files": [{"filename": file.name, "sha256": sha(file), "bytes": file.stat().st_size}],
        }
        os.rename(folder, directory / token)
    return result


def place_native(folder, transforms):
    """Use the transforms from the centered preview before Bambu slices the plate."""
    import zipfile
    from xml.dom import minidom
    from xml.etree import ElementTree as ET

    key = "3D/3dmodel.model"
    with zipfile.ZipFile(folder / "blank.3mf") as src:
        config = ET.fromstring(src.read("Metadata/model_settings.config"))
        names = {
            o.get("id"): o.find("metadata[@key='name']").get("value")
            for o in config.findall("object")
        }
        with minidom.parseString(src.read(key)) as doc:
            items = doc.getElementsByTagName("item")
            if len(items) != len(transforms) or set(names.values()) != set(transforms):
                raise ValueError("Studio could not keep every copy separate.")
            for item in items:
                name = names[item.getAttribute("objectid")]
                item.setAttribute("transform", transforms[name])
            core = doc.toxml(encoding="UTF-8")
        with zipfile.ZipFile(folder / "layout.3mf", "w", zipfile.ZIP_DEFLATED) as dst:
            for path in src.namelist():
                if path.endswith(".gcode"):
                    raise ValueError("A blank plate must have no toolpaths.")
                dst.writestr(path, core if path == key else src.read(path))

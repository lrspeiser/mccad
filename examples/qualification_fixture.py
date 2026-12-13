"""Generate a shareable STEP reference with repeated and mirrored parts and face finishes."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

import cadquery as cq
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Writer

from mccad.exchange import transform
from mccad.solids import extents
from mccad.step_instances import IDENTITY, write_instances


def make_fixture(target, reversed_order=False):
    base = cq.Solid.makeBox(130, 75, 9, (-65, -37.5, 0))
    right = (
        cq.Solid.makeBox(68, 38, 13, (-34, -19, 0))
        .cut(cq.Solid.makeCylinder(5, 15, (16, 5, -1)))
        .cut(cq.Solid.makeBox(12, 10, 15, (-34, -19, -1)))
    )
    left = right.mirror("YZ")
    pin = cq.Solid.makeCylinder(3, 12)
    cover = cq.Face.makePlane(85, 55, (0, 0, 0))
    wire = cq.Wire.assembleEdges([cq.Edge.makeLine((0, 0, 0), (9, 8, 0))])
    holder = cq.Compound.makeCompound(
        [cq.Solid.makeBox(6, 7, 3), cq.Face.makePlane(7, 4, (4, 8, 5)), wire]
    )
    shapes = {
        "base": base,
        "right": right,
        "left": left,
        "pin": pin,
        "cover": cover,
        "holder": holder,
    }
    defs = {key: {} for key in shapes}
    defs["base"]["rgba"] = [0.15, 0.19, 0.24, 1]
    defs["right"]["rgba"] = [0.12, 0.46, 0.53, 1]
    defs["left"]["rgba"] = [0.12, 0.46, 0.53, 1]
    defs["pin"]["rgba"] = [0.65, 0.70, 0.72, 1]
    defs["cover"]["rgba"] = [0.26, 0.59, 0.78, 0.34]
    faces = sorted(range(len(right.Faces())), key=lambda i: right.Faces()[i].Center().z)
    defs["right"]["face_rgba"] = {
        str(faces[0]): [0.19, 0.73, 0.31, 1],
        str(faces[-1]): [0.97, 0.37, 0.05, 1],
    }

    group = cq.Location((0, 0, 9))
    groups = {
        "tool": {"name": "Optical fixture", "matrix": IDENTITY},
        "tool.locators": {"name": "Locators", "matrix": transform(group)},
    }
    items = [
        ("table", "base", "Test plate", "", cq.Location()),
        ("normal", "right", "Right locator", "tool.locators", group * cq.Location((14, 15, 0))),
        (
            "mirror",
            "left",
            "Left mirrored locator",
            "tool.locators",
            group * cq.Location((-14, -15, 0), (0, 0, 1), 180),
        ),
        ("pin-one", "pin", "Dowel", "tool.locators", group * cq.Location((-54, -30, 0))),
        ("pin-two", "pin", "Dowel", "tool.locators", group * cq.Location((54, 30, 0))),
        ("clear", "cover", "Clear cover", "tool", cq.Location((0, 0, 46))),
        ("guide", "holder", "Mixed reference", "tool", cq.Location((-62, 28, 0))),
    ]
    if reversed_order:
        items.reverse()
    rows = [
        {
            "id": identifier,
            "ref": ref,
            "names": [title],
            "parent": parent,
            "matrix": transform(loc),
            "bounds": list(extents(shapes[ref].moved(loc))),
        }
        for identifier, ref, title, parent, loc in items
    ]
    STEPCAFControl_Writer()
    Interface_Static.SetCVal_s("write.step.schema", "AP242DIS")
    write_instances(target, rows, defs, shapes, groups)
    # Freeze the transient exchange timestamp so the checked-in fixture has a stable digest.
    data = target.read_text()
    first = data.index("FILE_NAME(")
    second = data.index(";", first)
    tag = datetime(2026, 12, 12, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%S")
    import re

    header = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", tag, data[first:second])
    target.write_text(data[:first] + header + data[second:])
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--reorder", action="store_true")
    args = parser.parse_args()
    make_fixture(args.path, args.reorder)

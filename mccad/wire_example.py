"""Offline, repeatable bench case for the normal imported-assembly planner."""

from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq

from .assembly_edit import installed
from .imports import install


def lamp(request):
    # A light inside a hinged instrument case, fed by a fixed two-pole socket.
    # Contacts and net assignments are design inputs. No route or result is prescribed.
    product = cq.Assembly(name="Inspection lamp")

    def box(name, center, dims, color=(0.45, 0.56, 0.64)):
        product.add(
            cq.Workplane("XY").box(*dims).translate(center), name=name, color=cq.Color(*color)
        )

    box("Tray", (0, 58, 2), (156, 124, 4))
    box("Lid", (0, 58, 73), (156, 116, 4), (0.12, 0.25, 0.34))
    for side in (-1, 1):
        box(f"Side{side}", (side * 76, 58, 34), (4, 124, 60))
    box("Rear", (0, -2, 34), (148, 4, 60))
    box("Front", (0, 118, 34), (148, 4, 60))
    product.add(cq.Workplane("YZ").circle(4).extrude(156).translate((-78, 0, 70)), name="Hinge")
    box("Driver", (0, 78, 8), (64, 35, 8), (0.03, 0.36, 0.32))
    box("Lamp", (0, 78, 67), (95, 33, 8), (0.04, 0.52, 0.48))
    for sign, x in (("P", -15), ("N", 15)):
        for prefix, z in (("J1", 15), ("J2", 60)):
            box(prefix + sign, (x, 78, z), (6, 6, 6), (0.91, 0.69, 0.30))
    with TemporaryDirectory() as directory:
        path = Path(directory) / "light.step"
        product.export(str(path))
        digest = install(path)
    ids = {r["names"][-1]: r["id"] for r in installed(digest)["instances"]}
    pins = []
    nets = []
    for sign, x in (("P", -15), ("N", 15)):
        for prefix, z, normal in (("J1", 18, 1), ("J2", 57, -1)):
            name = prefix + sign
            pins.append(
                {
                    "name": name,
                    "occurrence": ids[name],
                    "point_mm": [x, 78, z],
                    "exit_axis": [0, 0, normal],
                    "confirmed": True,
                    "evidence": "Example socket face center",
                }
            )
        nets.append(
            {
                "name": "LED_" + sign,
                "pins": ["J1" + sign, "J2" + sign],
                "od_mm": 2.0,
                "confirmed": True,
                "evidence": "Lamp design schedule",
            }
        )
    motion = {
        "name": "Lid",
        "moving": [ids[n] for n in ("Lid", "Lamp", "J2P", "J2N")],
        "axis": [1, 0, 0],
        "pivot_mm": [0, 0, 70],
        "lower": 0,
        "upper": 90,
        "samples": 10,
        "basis": "Example hinge axis and opening stop",
    }
    return type(request).model_validate(
        {
            **request.model_dump(),
            "source": digest,
            "example": None,
            "pins": pins,
            "nets": nets,
            "motions": [motion],
            "refresh_catalog": False,
        }
    )

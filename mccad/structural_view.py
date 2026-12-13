"""Export volume fields and mesh-derived colored surface views."""

from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, tostring

import numpy as np

from .assembly_assets import glb

STOPS = np.array([[0.15, 0.30, 0.62], [0.04, 0.68, 0.72], [0.97, 0.81, 0.23], [0.77, 0.20, 0.15]])
BINS = 18


def fields_glb(root, mesh, u, magnitude, stress, display, load, occurrence):
    facets = mesh.boundary_facets()
    triangles = mesh.facets[:, facets].T.copy()
    owners = mesh.f2t[0, facets]
    if np.any(owners < 0):
        raise ValueError("Analysis surface lost its adjacent tetrahedron")
    points = mesh.p.T
    edges = points[triangles]
    normal = np.cross(edges[:, 1] - edges[:, 0], edges[:, 2] - edges[:, 0])
    centers = points[mesh.t[:, owners].T].mean(axis=1)
    inward = ((centers - edges[:, 0]) * normal).sum(axis=1) > 0
    triangles[inward] = triangles[inward][:, [0, 2, 1]]
    palettes = []
    for value in np.linspace(0, 1, BINS):
        colors = [
            float(np.interp(value, np.linspace(0, 1, len(STOPS)), STOPS[:, i])) for i in range(3)
        ]
        palettes.append(colors + [1.0])
    results = []
    with TemporaryDirectory(dir=root) as cache:
        cache = Path(cache)
        for name, values, maximum, unit, factor in (
            (
                "displacement",
                magnitude[triangles].mean(axis=1),
                float(magnitude.max()),
                "mm",
                display,
            ),
            ("stress", stress[owners], float(stress.max()), "MPa", 0),
        ):
            vertices = points + u * factor
            face = np.minimum((values * BINS / max(maximum, 1e-30)).astype(int), BINS - 1)
            np.savez(cache / "field.npz", v=vertices, f=triangles, face=face)
            tree = {
                "definitions": {
                    "field": {
                        "triangles": len(triangles),
                        "rgba": palettes[0],
                        "face_rgba": {str(i): c for i, c in enumerate(palettes)},
                    }
                },
                "instances": [
                    {
                        "id": occurrence,
                        "ref": "field",
                        "names": [occurrence],
                        "matrix": np.eye(4).tolist(),
                    }
                ],
            }
            path = root / f"view-{load}-{name}.glb"
            glb(cache, tree, path)
            results.append(
                {
                    "kind": name,
                    "file": path.name,
                    "unit": unit,
                    "maximum": maximum,
                    "visual_displacement_scale": factor,
                    "colors": palettes,
                }
            )
    return results


def write_vtu(path, points, tets, displacement, stress):
    """Simple VTK XML with vertex displacements and the sampled element stress peak."""
    tets = tets.copy()
    vertices = points[tets]
    inverted = np.linalg.det(vertices[:, 1:] - vertices[:, :1]) < 0
    tets[inverted] = tets[inverted][:, [0, 2, 1, 3]]
    root = Element("VTKFile", type="UnstructuredGrid", version="0.1", byte_order="LittleEndian")
    grid = SubElement(root, "UnstructuredGrid")
    piece = SubElement(grid, "Piece", NumberOfPoints=str(len(points)), NumberOfCells=str(len(tets)))

    def array(parent, name, values, kind, components=1):
        node = SubElement(
            parent,
            "DataArray",
            type=kind,
            Name=name,
            format="ascii",
            NumberOfComponents=str(components),
        )
        node.text = " ".join(map(str, np.asarray(values).ravel()))

    array(SubElement(piece, "Points"), "position_mm", points, "Float64", 3)
    cells = SubElement(piece, "Cells")
    array(cells, "connectivity", tets, "Int32")
    array(cells, "offsets", np.arange(1, len(tets) + 1) * 4, "Int32")
    array(cells, "types", np.full(len(tets), 10), "UInt8")
    array(SubElement(piece, "PointData"), "displacement_mm", displacement, "Float64", 3)
    array(SubElement(piece, "CellData"), "sampled_von_mises_MPa", stress, "Float64")
    path.write_bytes(tostring(root, encoding="utf-8", xml_declaration=True))

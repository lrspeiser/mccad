"""Render the original components for the study viewer. Uses the bundled VTK runtime."""

import numpy as np

from ..imports import home
from .source import BEAR, components, donor, read, transform, verify


def renderer(dest):
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

    dest.mkdir(exist_ok=True, parents=True)

    def actor(v, f, color):
        data = vtk.vtkPolyData()
        pts = vtk.vtkPoints()
        pts.SetData(numpy_to_vtk(np.ascontiguousarray(v, dtype=np.float32), deep=1))
        data.SetPoints(pts)
        cells = vtk.vtkCellArray()
        cells.SetData(3, numpy_to_vtkIdTypeArray(np.asarray(f, dtype=np.int64).ravel(), deep=1))
        data.SetPolys(cells)
        normals = vtk.vtkPolyDataNormals()
        normals.SetInputData(data)
        normals.SetFeatureAngle(32)
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(normals.GetOutputPort())
        obj = vtk.vtkActor()
        obj.SetMapper(mapper)
        prop = obj.GetProperty()
        prop.SetColor(*(bytes.fromhex(color)[i] / 255 for i in range(3)))
        prop.SetAmbient(0.33)
        prop.SetDiffuse(0.69)
        prop.SetSpecular(0.16)
        prop.SetSpecularPower(26)
        return obj

    def snap(name, items, focus, angle, span, w, h):
        scene = vtk.vtkRenderer()
        win = vtk.vtkRenderWindow()
        win.SetOffScreenRendering(1)
        win.SetAlphaBitPlanes(1)
        win.SetSize(w, h)
        win.AddRenderer(scene)
        scene.SetBackgroundAlpha(0.0)
        for item in items:
            scene.AddActor(item)
        cam = scene.GetActiveCamera()
        cam.ParallelProjectionOn()
        cam.SetFocalPoint(*focus)
        cam.SetPosition(*(np.array(focus) + np.array(angle) * 1800))
        cam.SetViewUp(0, 0, 1)
        cam.SetParallelScale(span / 2)
        scene.ResetCameraClippingRange()
        win.Render()
        pixels = vtk.vtkWindowToImageFilter()
        pixels.SetInput(win)
        pixels.SetInputBufferTypeToRGBA()
        pixels.ReadFrontBufferOff()
        pixels.Update()
        writer = vtk.vtkPNGWriter()
        writer.SetInputConnection(pixels.GetOutputPort())
        writer.SetFileName(str(dest / (name + ".png")))
        writer.Write()
        win.Finalize()

    return actor, snap


def render(path, dest):
    verify(path)
    actor, snap = renderer(dest)
    kit = []
    chassis = []
    battery = []
    cache = {}
    for key, ref, names, loc, s in components(read(path)):
        if ref not in cache:
            points, faces = s.tessellate(0.35, 0.38)
            cache[ref] = (np.array([p.toTuple() for p in points]), faces)
        v, f = cache[ref]
        if not len(f):
            continue
        mat = np.array(transform(loc))
        world = v @ mat[:3, :3].T + mat[:3, 3]
        # +X forward, +Y left
        world = np.stack([-world[:, 1] - 299.212, world[:, 0], world[:, 2] + 51.562], axis=1)
        frame = key.startswith("1.231.")
        color = "a5b8c9" if frame else "77c6d6"
        if key in ["1.15", "1.26"]:
            color = "3268aa"
        elif "tread" in names[-1].lower() or "belt" in names[-1].lower():
            color = "314355"
        elif key.startswith("1.231.28."):
            color = "8aa2b7"
        elif not frame and ("Intake" in names[-1] or "Shaft" in names[-1]):
            color = "ffae46"
        if key == "1.231.28.20":
            color = "40bcb0"
        if key == "1.231.28.26":
            color = "ffad49"
        if key == "1.231.28.19":
            color = "25364c"
        obj = actor(world, f, color)
        kit.append(obj)
        if frame or key in ("1.15", "1.26"):
            chassis.append(obj)
        if key.startswith("1.231.28."):
            battery.append(obj)
    snap("kit", kit, (0, 0, 245), (1, -1.45, 0.86), 925, 1100, 800)
    snap("battery", battery, (-249, 101, 130), (0.85, -1, -0.65), 318, 760, 580)
    snap("frame", chassis, (50, 0, 200), (0, -1, 0), 500, 1080, 600)
    moved = []
    for p in donor():
        mat = np.array(p["matrix"])
        with np.load(home(BEAR) / "library" / (p["ref"].split(":")[1] + ".npz")) as z:
            if len(z["f"]):
                moved.append(
                    actor(
                        z["v"] @ mat[:3, :3].T + mat[:3, 3],
                        z["f"],
                        "ffac43" if p["id"].startswith("1.6.") else "49cebc",
                    )
                )
    snap("donor", moved, (450, 0, 200), (0, -1, 0), 500, 840, 600)

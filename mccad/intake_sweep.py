"""Sample rigid hinge motion, screen triangle pairs and confirm selected hits on source B-reps."""

from functools import lru_cache

import numpy as np
from scipy.spatial import ConvexHull, QhullError

from .assembly_edit import selected, shape_library
from .packages import sha


def rotation(degrees, axis=(0, 0), offset=(0, 0)):
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    a = np.eye(4)
    a[0, 0] = a[2, 2] = c
    a[0, 2] = -s
    a[2, 0] = s
    x, z = axis
    a[:3, 3] = [x - c * x + s * z + offset[0], 0, z - s * x - c * z + offset[1]]
    return a


def apply(vertices, m):
    return vertices @ m[:3, :3].T + m[:3, 3]


def center(p):
    return np.asarray(p["bounds"]).reshape(2, 3).mean(axis=0)[[0, 2]]


def ids(tree, keys):
    return {p["id"] for k in keys for p in selected(tree, k)}


def polydata(v, t):
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData

    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.ascontiguousarray(v, dtype=float), deep=True))
    faces = vtkCellArray()
    faces.SetData(
        numpy_to_vtkIdTypeArray(np.arange(len(t) + 1, dtype=np.int64) * 3, deep=True),
        numpy_to_vtkIdTypeArray(t.ravel().astype(np.int64), deep=True),
    )
    pd = vtkPolyData()
    pd.SetPoints(points)
    pd.SetPolys(faces)
    return pd


def matcher(first, second):
    from vtkmodules.vtkCommonMath import vtkMatrix4x4
    from vtkmodules.vtkFiltersModeling import vtkCollisionDetectionFilter

    test = vtkCollisionDetectionFilter()
    test.SetInputData(0, first)
    test.SetInputData(1, second)
    test.SetMatrix(1, vtkMatrix4x4())
    test.SetCollisionModeToFirstContact()
    test.SetNumberOfCellsPerNode(5)

    def query(m):
        ma = vtkMatrix4x4()
        ma.DeepCopy(m.ravel())
        test.SetMatrix(0, ma)
        test.Update()
        return test.GetNumberOfContacts() > 0

    return query


def bounds(v):
    return np.r_[v.min(0), v.max(0)]


def paired(a, b):
    # Only allocate the overlap mask for a small batch, even for a large CAD import.
    for i in range(0, len(a), 48):
        v = a[i : i + 48, None, :]
        ok = ((v[:, :, :3] < b[None, :, 3:] - 0.01) & (v[:, :, 3:] > b[None, :, :3] + 0.01)).all(2)
        for x, y in zip(*np.nonzero(ok), strict=True):
            yield int(x) + i, int(y)


class MechanismCAD:
    def __init__(self, host, donor, row, cfg):
        from .fleet_worker import composed

        self.cfg = cfg
        self.local = lru_cache(maxsize=512)(self.local)
        self.surface = lru_cache(maxsize=300)(self.surface)
        self.row = row
        self.rows, self.defs, self.groups = composed(host, donor, row["shift_mm"], row["lift_mm"])
        self.parts = {p["id"]: p for p in self.rows}
        self.libraries, self.shapes, self.native = shape_library(self.defs)
        self.fixed = []
        self.arm = []
        self.frame = []
        self.extra = {}
        h = cfg.hinge
        moving = ids(donor["tree"], h.moving)
        if not moving or not moving <= {p["id"] for p in donor["donor"]} or len(moving) > 1500:
            raise ValueError("Select up to 1500 moving intake components")
        self.compliant = {"transfer-" + k for k in ids(donor["tree"], h.compliant)}
        if not self.compliant <= {"transfer-" + k for k in moving}:
            raise ValueError("Compliant selections must move with the intake")
        self.axis = self.find_axis(h.axis)
        if "receiver-" + cfg.receiver_ref not in self.parts:
            raise ValueError("Select a retained receiver occurrence")
        self.rocker = set()
        if h.rocker:
            self.rocker = {"transfer-" + k for k in ids(donor["tree"], h.rocker.moving)}
            if (
                not self.rocker <= {"transfer-" + k for k in moving}
                or "transfer-" + h.upper not in self.rocker
                or "transfer-" + h.lower in self.rocker
            ):
                raise ValueError(
                    "Rocker must be a subset of the arm containing the upper but not the lower roller"
                )
            if not set(h.rocker.axis) <= moving:
                raise ValueError("Select rocker pivot references carried by the arm")
            self.pin = self.find_axis(h.rocker.axis)
        for p, q in cfg.source_pairs:
            if p == q or not {p, q} <= moving:
                raise ValueError("Select distinct arm occurrences for a source check")
        if not {h.lower, h.upper} <= moving:
            raise ValueError("Choose two moving roller occurrences")
        self.receiver = self.parts["receiver-" + cfg.receiver_ref]
        receiver = (
            ids(host["tree"], [cfg.receiver_moving_group]) if cfg.receiver_moving_group else set()
        )
        if receiver and (
            cfg.receiver_ref not in receiver or not receiver <= {p["id"] for p in host["host"]}
        ):
            raise ValueError("Receiver must be a retained host group containing its datum")
        self.arrivals = {}
        for p in self.rows:
            key = p["id"]
            short = key.split("-", 1)[1]
            if key.startswith("receiver-"):
                self.frame.append(key)
                if short in receiver:
                    axis = cfg.receiver_datum_xz_mm
                    shift = np.asarray(cfg.receiver_xz_mm) - axis
                    self.arrivals[key] = rotation(cfg.receiver_direction_deg, axis, shift)
            else:
                (self.arm if short in moving else self.fixed).append(key)
        self.angles = np.linspace(
            h.stow_deg,
            h.deploy_deg,
            int(np.ceil(abs(h.deploy_deg - h.stow_deg) / cfg.step_deg)) + 1,
        )
        self.transforms = [rotation(angle, self.axis) for angle in self.angles]
        self.skipped = set()
        self.hulls = {k: self.hull(k) for k in self.arm}
        self.positions = np.asarray(
            [[bounds(apply(self.hulls[k], m)) for k in self.arm] for m in self.transforms]
        )

    def find_axis(self, keys):
        if any("transfer-" + k not in self.parts for k in keys):
            raise ValueError("Select two pivot occurrences")
        refs = [self.parts["transfer-" + k] for k in keys]
        a, b = map(center, refs)
        if np.linalg.norm(a - b) > 1 or abs(refs[0]["bounds"][1] - refs[1]["bounds"][1]) < 10:
            raise ValueError(
                "Choose two axially separated concentric references on the lateral hinge"
            )
        return (a + b) / 2

    def relocate(self, p, m):
        p["matrix"] = (m @ np.asarray(p["matrix"])).tolist()
        from itertools import product

        p["bounds"] = bounds(
            apply(np.asarray(list(product(*np.array(p["bounds"]).reshape(2, 3).T))), m)
        ).tolist()

    def local(self, ref):
        m = self.defs[ref]
        file = self.libraries[m["source"]] / (m["library_ref"] + ".npz")
        if m.get("mesh_sha256") and sha(file) != m["mesh_sha256"]:
            raise ValueError("Changed mesh")
        with np.load(file) as data:
            return data["v"], data["f"]

    def mesh(self, key):
        p = self.parts[key]
        v, t = self.local(p["ref"])
        return apply(v, np.asarray(p["matrix"])), t

    def surface(self, key):
        v, t = self.mesh(key)
        if not len(t):
            self.skipped.add(key)
            return None
        return polydata(v, t)

    def hull(self, key):
        v, _ = self.mesh(key)
        if not len(v):
            self.skipped.add(key)
            from itertools import product

            return np.asarray(list(product(*np.array(self.parts[key]["bounds"]).reshape(2, 3).T)))
        try:
            j = ConvexHull(v[:, [0, 2]]).vertices
            return v[np.r_[j, np.argmin(v[:, 1]), np.argmax(v[:, 1])]]
        except QhullError:
            return v

    def body(self, key, m=None):
        from .exchange import placement

        p = self.parts[key]
        pose = np.array(p["matrix"])
        if m is not None:
            pose = m @ pose
        obj = self.extra[key] if key in self.extra else self.native(p["ref"])
        return obj.moved(placement(pose))

    def overlap(self, a, b, m):
        try:
            c = self.body(a, m).intersect(self.body(b))
            if c.isValid():
                return round(sum(abs(s.Volume()) for s in c.Solids()), 5)
        except (ValueError, RuntimeError):
            pass
        return None

    def sweep(self, targets, label, *, last_only=False):
        if not targets:
            return []
        fixed = np.asarray([self.parts[k]["bounds"] for k in targets])
        checks = {}
        for i, boxes in enumerate(self.positions):
            if last_only and i != len(self.positions) - 1:
                continue
            for j, k in paired(boxes, fixed):
                checks.setdefault((self.arm[j], targets[k]), []).append(i)
        if sum(map(len, checks.values())) > 100000:
            raise ValueError("Narrow the moving selection or use fewer samples")
        hits = []
        for (a, b), frames in checks.items():
            va = self.surface(a)
            vb = self.surface(b)
            if va is None or vb is None:
                continue
            test = matcher(va, vb)
            contact = [i for i in frames if test(self.transforms[i])]
            if contact:
                hits.append({"a": a, "b": b, "zone": label, "frames": contact})
        # Confirm bounded representative poses. Triangle contact alone does not imply penetration.
        for event in sorted(
            hits, key=lambda e: (len(e["frames"]) == len(self.angles), -len(e["frames"]))
        )[:8]:
            frame = event["frames"][len(event["frames"]) // 2]
            event.update(
                witness_frame=frame,
                intersection_mm3=self.overlap(event["a"], event["b"], self.transforms[frame]),
            )
        return hits

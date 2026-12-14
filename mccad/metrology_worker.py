"""Exact OCCT queries on reopened STEP, isolated from the MCP process."""

import json
import math
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import cadquery as cq
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

from .cad_reopen import reopen_exchange
from .metrology import (
    GeometryMeasure,
    GeometryQuery,
    PointValue,
    ReferenceResolve,
    ViewerEdges,
    identity,
)
from .model_tree import feature_nodes
from .packages import save, sha
from .solids import extents, location
from .study import digest
from .travel_check import reopen as reopen_native

EPS = 1e-6
TOPOLOGY = {"face": "Faces", "edge": "Edges", "vertex": "Vertices"}
CANONICAL = {"PLANE", "CYLINDER", "LINE", "CIRCLE", "VERTEX"}


def point(value):
    return list(value.toTuple())


def vertex(value):
    return cq.Vertex.makeVertex(*value)


def closest(first, second):
    solution = BRepExtrema_DistShapeShape(first.wrapped, second.wrapped)
    if not solution.IsDone() or solution.NbSolution() < 1:
        raise ValueError("The kernel did not resolve a minimum distance")
    a = list(solution.PointOnShape1(1).Coord())
    b = list(solution.PointOnShape2(1).Coord())
    return solution.Value(), a, b, solution.InnerSolution()


def curve_support(shape, surface):
    if surface == "LINE":
        return {
            "origin_mm": point(shape.startPoint()),
            "direction": point((shape.endPoint() - shape.startPoint()).normalized()),
            "axis": True,
        }
    if surface == "PLANE":
        return {"origin_mm": point(shape.Center()), "direction": point(shape.normalAt())}
    if surface == "CIRCLE":
        primitive = shape._geomAdaptor().Circle()
    elif surface == "CYLINDER":
        primitive = shape._geomAdaptor().Cylinder()
    elif surface == "SPHERE":
        primitive = shape._geomAdaptor().Sphere()
        return {"origin_mm": list(primitive.Location().Coord()), "radius_mm": primitive.Radius()}
    else:
        return {}
    return {
        "origin_mm": list(primitive.Location().Coord()),
        "direction": list(primitive.Axis().Direction().Coord()),
        "radius_mm": primitive.Radius(),
        "axis": True,
    }


def descriptor(shape, kind):
    surface = shape.geomType() if kind in {"face", "edge"} else kind.upper()
    data = {
        "geometry": surface,
        "center_mm": point(shape.Center()),
        "bounds_mm": list(extents(shape)),
        **curve_support(shape, surface),
    }
    if kind == "face":
        data.update(area_mm2=shape.Area(), boundary_count=len(shape.Edges()))
    elif kind == "edge":
        data.update(length_mm=shape.Length(), closed=shape.IsClosed())
    elif kind == "occurrence":
        solids = shape.Solids()
        data.update(solids=len(solids), volume_mm3=sum(s.Volume() for s in solids))
    return data


def rounded(value):
    if isinstance(value, float):
        result = round(value, 7)
        return result if result else 0.0
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(v) for v in value]
    return value


def boundary_samples(edge):
    if edge.geomType() in {"LINE", "CIRCLE"}:
        return None
    samples = sorted(rounded(point(edge.positionAt(at))) for at in (0.2, 0.5, 0.8))
    return samples


def fingerprint(shape, kind):
    local = rounded(descriptor(shape, kind))
    # Circle seam and edge orientation are allowed to change during STEP readback.
    if local["geometry"] == "LINE":
        local.pop("origin_mm", None)
    axis = local.get("direction")
    if axis:
        local["direction"] = min(axis, [-value if value else 0.0 for value in axis])
    if kind == "edge" and not local["closed"]:
        local["vertices"] = sorted(rounded(point(v.Center())) for v in shape.Vertices())
        local["samples"] = boundary_samples(shape)
    elif kind == "face":
        local["boundary"] = sorted(fingerprint(edge, "edge") for edge in shape.Edges())
    return digest(local)


@dataclass
class Entity:
    key: str
    kind: str
    occurrence: str | None
    local: cq.Shape | None
    pose: cq.Location
    semantic: dict | None = None

    def world(self):
        return self.local.moved(self.pose) if self.local is not None else None

    def data(self, source_id, duplicates=1):
        ref = {
            "source_id": source_id,
            "occurrence": self.occurrence,
            "kind": self.kind,
            "key": self.key,
        }
        if self.semantic is not None:
            data = self.semantic
        else:
            data = descriptor(self.world(), self.kind)
        return {"reference": ref, "unique": duplicates == 1, **data}


class Model:
    def __init__(self, root):
        data = json.loads((root / "metrology-pin.json").read_text())
        self.pin = data["pin"]
        self.source_id = identity(self.pin)
        self.step_digest = sha(root / "assembly.step")
        self.intent = data["metadata"] or {}
        self.plan = None
        self.cache = {}
        if self.pin["kind"] == "native":
            self.plan = json.loads((root / "plan.json").read_text())
            parts, _ = reopen_native(root, self.plan)
            self.definitions = {
                key: row["part"] for key, row in self.plan["model"]["occurrences"].items()
            }
            self.parts = {key: parts[name] for key, name in self.definitions.items()}
            self.poses = {key: location(self.plan["placements"][key]) for key in self.parts}
        else:
            self.parts, _, self.poses = reopen_exchange(root)
            tree = json.loads((root / "edit-tree.json").read_text())
            self.definitions = {row["id"]: row["ref"] for row in tree["instances"]}

    def info(self):
        return {
            "source": self.pin,
            "source_id": self.source_id,
            "step_sha256": self.step_digest,
            "frame": "assembly",
            "length_unit": "mm",
            "angle_unit": "deg",
        }

    def features(self, occurrence):
        graph = self.plan["model"]
        body = graph["parts"][self.definitions[occurrence]]["body"]
        nodes = {
            row["id"]: row
            for name, feature in graph["features"].items()
            for row in feature_nodes(name, feature)
        }
        visited, pending = set(), ["feature." + body]
        while pending:
            key = pending.pop()
            if key in visited:
                continue
            visited.add(key)
            node = nodes[key]
            pending.extend(node["depends_on"])
            yield Entity(key, "feature", occurrence, None, cq.Location(), node)

    def datums(self, occurrence, kind):
        if kind == "connector":
            definition = self.plan["model"]["parts"][self.definitions[occurrence]]
            for name, spec in definition.get("connectors", {}).items():
                pose = self.poses[occurrence] * location(spec)
                tr = pose.wrapped.Transformation()
                origin = [tr.Value(i, 4) for i in (1, 2, 3)]
                axis = [tr.Value(i, 3) for i in (1, 2, 3)]
                yield Entity(
                    name,
                    kind,
                    occurrence,
                    vertex(origin),
                    cq.Location(),
                    {
                        "geometry": "CONNECTOR",
                        "origin_mm": origin,
                        "direction": axis,
                        "axis": True,
                    },
                )
        else:
            for name, spec in self.intent.get("interfaces", {}).items():
                frame = spec.get("frame")
                pose = location(self.plan["frame_poses"][frame]) if frame else cq.Location()
                witness = vertex(spec["point_mm"]).moved(pose)
                yield Entity(
                    name,
                    kind,
                    None,
                    witness,
                    cq.Location(),
                    {
                        "geometry": "INTERFACE",
                        "origin_mm": point(witness.Center()),
                        "description": spec["description"],
                        "datum_frame": frame,
                    },
                )

    def entries(self, occurrence, kind):
        identity_key = (occurrence, kind)
        if identity_key in self.cache:
            return self.cache[identity_key]
        if kind in TOPOLOGY:
            part = self.parts.get(occurrence)
            if part is None:
                return []
            shapes = getattr(part, TOPOLOGY[kind])()
            if len(shapes) > 8192:
                raise ValueError(
                    "Topology limit exceeded for this occurrence. Query occurrence bounds"
                )
            rows = [
                Entity(fingerprint(shape, kind), kind, occurrence, shape, self.poses[occurrence])
                for shape in shapes
            ]
        elif kind == "occurrence":
            names = (
                [occurrence]
                if occurrence in self.parts
                else sorted(self.parts)
                if occurrence is None
                else []
            )
            rows = [Entity(key, kind, key, self.parts[key], self.poses[key]) for key in names]
        elif self.plan and (occurrence in self.parts or kind == "interface"):
            rows = list(
                self.features(occurrence) if kind == "feature" else self.datums(occurrence, kind)
            )
        else:
            rows = []
        self.cache[identity_key] = sorted(rows, key=lambda row: row.key)
        return self.cache[identity_key]

    def entity(self, reference):
        if reference.source_id != self.source_id:
            raise ValueError("Reference scope changed before measurement")
        candidates = [
            row
            for row in self.entries(reference.occurrence, reference.kind)
            if row.key == reference.key
        ]
        if len(candidates) != 1:
            raise ValueError(f"Geometry reference is {'ambiguous' if candidates else 'missing'}")
        return candidates[0]


def viewer_edges(model, request):
    entries = model.entries(request.occurrence, "edge")
    counts = Counter(row.key for row in entries)
    edges = []
    for row in entries:
        data = row.data(model.source_id, counts[row.key])
        segments = {"LINE": 2, "CIRCLE": 49}.get(data["geometry"], 25)
        points, _ = row.world().sample(segments)
        data["samples_mm"] = [point(sample) for sample in points]
        if data["closed"] and len(points) > 1 and (points[-1] - points[0]).Length > EPS:
            data["samples_mm"].append(data["samples_mm"][0])
        edges.append(data)
    return model.info() | {"edges": edges}


def query(model, request):
    entries = model.entries(request.occurrence, request.kind)
    counts = Counter(row.key for row in entries)
    if request.at_mm is not None:
        probe = vertex(request.at_mm)
        distances = []
        for row in entries:
            world = row.world()
            bounds = extents(world)
            if any(
                max(lo - value, value - hi) > request.snap_mm
                for lo, hi, value in zip(bounds[:3], bounds[3:], request.at_mm, strict=True)
            ):
                continue
            distance, _, snapped, _ = closest(probe, world)
            if distance <= request.snap_mm:
                distances.append((row, distance, snapped))
        distances.sort(key=lambda x: (x[1], x[0].key))
        if not distances:
            return model.info() | {
                "status": "missing",
                "items": [],
                "next_offset": None,
                "total": 0,
            }
        nearest = distances[0][1]
        tied = sum(abs(distance - nearest) <= EPS for _, distance, _ in distances)
        page = [
            row.data(model.source_id, counts[row.key])
            | {
                "pick_distance_mm": distance,
                "snapped_point_mm": snapped,
            }
            for row, distance, snapped in distances[request.offset : request.offset + request.limit]
        ]
        status = "resolved" if tied == 1 and counts[distances[0][0].key] == 1 else "ambiguous"
        end = request.offset + request.limit
        matched = {}
        if status == "resolved":
            row, distance, snapped = distances[0]
            matched["match"] = row.data(model.source_id) | {
                "pick_distance_mm": distance,
                "snapped_point_mm": snapped,
            }
        return (
            model.info()
            | matched
            | {
                "items": page,
                "status": status,
                "total": len(distances),
                "next_offset": end if end < len(distances) else None,
            }
        )
    end = request.offset + request.limit
    page = [row.data(model.source_id, counts[row.key]) for row in entries[request.offset : end]]
    return model.info() | {
        "status": "listed",
        "items": page,
        "total": len(entries),
        "next_offset": end if end < len(entries) else None,
    }


def operand(model, reference):
    if isinstance(reference, PointValue):
        return vertex(reference.point_mm), {"geometry": "POINT", "origin_mm": reference.point_mm}
    entity = model.entity(reference)
    shape = entity.world()
    if shape is None:
        raise ValueError(
            "Feature history is semantic. Select a face, edge or occurrence for geometry"
        )
    return shape, entity.data(model.source_id)


def measure_one(model, check):
    shape, first = operand(model, check.first)
    second = None
    extra = {}
    if check.metric == "bounds":
        span = extents(shape)
        extra = {
            "bounds_mm": list(span),
            "size_mm": [high - low for low, high in zip(span[:3], span[3:], strict=True)],
        }
        value, unit = None, "mm"
    elif check.metric == "radius":
        if "radius_mm" not in first:
            raise ValueError("Radius requires a circular edge, cylindrical face or spherical face")
        value, unit = first["radius_mm"], "mm"
        extra = {"diameter_mm": 2 * value}
    else:
        other, second = operand(model, check.second)
        if check.metric == "distance":
            value, a, b, inside = closest(shape, other)
            unit = "mm"
            extra = {"witness_mm": [a, b], "contained": inside}
        else:
            if "direction" not in first or "direction" not in second:
                raise ValueError("Choose geometry with an analytic axis or planar normal")
            a, b = cq.Vector(*first["direction"]), cq.Vector(*second["direction"])
            angle = math.degrees(math.atan2(a.cross(b).Length, abs(a.dot(b))))
            if check.metric == "angle":
                value, unit = angle, "deg"
            else:
                if not (first.get("axis") and second.get("axis") and angle <= 1e-5):
                    raise ValueError("Axis offset requires two parallel analytic axes")
                delta = cq.Vector(*second["origin_mm"]) - cq.Vector(*first["origin_mm"])
                perpendicular = delta - a * delta.dot(a)
                value, unit = perpendicular.Length, "mm"
    minimum, maximum = check.min_value, check.max_value
    passed = (
        None
        if minimum is None and maximum is None
        else ((minimum is None or value >= minimum) and (maximum is None or value <= maximum))
    )
    return {
        "id": check.id,
        "metric": check.metric,
        "value": value,
        "unit": unit,
        "passed": passed,
        "min_value": minimum,
        "max_value": maximum,
        "first": first,
        "second": second,
        **extra,
    }


def resolve(origin, target, reference):
    before = origin.entity(reference)
    entries = target.entries(reference.occurrence, reference.kind)
    counts = Counter(row.key for row in entries)
    same_body = origin.definitions.get(reference.occurrence) == target.definitions.get(
        reference.occurrence
    )
    found = [row for row in entries if row.key == before.key]
    analytic = (
        reference.kind not in TOPOLOGY
        or descriptor(before.local, before.kind)["geometry"] in CANONICAL
    )
    trace = {
        "origin": origin.info(),
        "target": target.info(),
        "previous": before.data(origin.source_id),
    }
    if len(found) == 1 and same_body and analytic:
        basis = (
            "matched local analytic geometry"
            if reference.kind in TOPOLOGY
            else "matched named entity"
        )
        return trace | {
            "status": "resolved",
            "basis": basis,
            "match": found[0].data(target.source_id),
        }
    if reference.kind in TOPOLOGY:
        family = descriptor(before.local, before.kind)["geometry"]
        options = [row for row in entries if descriptor(row.local, row.kind)["geometry"] == family]
        options.sort(key=lambda row: ((row.local.Center() - before.local.Center()).Length, row.key))
    else:
        options = entries
    status = "missing" if not options else "review_required" if len(options) == 1 else "ambiguous"
    return trace | {
        "status": status,
        "candidate_count": len(options),
        "candidates": [row.data(target.source_id, counts[row.key]) for row in options[:12]],
    }


def run(root):
    job = json.loads((root / "metrology-request.json").read_text())
    payload = json.dumps(job["request"])
    mode = job["mode"]
    try:
        if mode == "resolve":
            request = ReferenceResolve.model_validate_json(payload)
            result = resolve(Model(root / "before"), Model(root / "after"), request.reference)
        else:
            model = Model(root)
            if mode == "query":
                result = query(model, GeometryQuery.model_validate_json(payload))
            elif mode == "viewer_edges":
                result = viewer_edges(model, ViewerEdges.model_validate_json(payload))
            else:
                request = GeometryMeasure.model_validate_json(payload)
                rows = [measure_one(model, check) for check in request.checks]
                result = model.info() | {
                    "measurements": rows,
                    "checks_passed": all(row["passed"] is not False for row in rows),
                }
    except ValueError as error:
        result = {"error": str(error)}
    save(root, "geometry-review.json", result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))

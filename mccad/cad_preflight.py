"""Session-independent input checks. The native compiler remains authoritative."""

from math import cos, hypot, isfinite, radians, sin

LIMITS = {"features": 2048, "parts": 256, "occurrences": 1024, "frames": 128}


def rotations(graph):
    graph = graph.copy()
    errors = []
    for group in ("occurrences", "frames"):
        rows = graph.get(group)
        if not isinstance(rows, dict):
            continue
        graph[group] = rows.copy()
        for name, row in rows.items():
            if not isinstance(row, dict) or "axis_angle" not in row:
                continue
            a = row["axis_angle"]
            try:
                if "rotation" in row or not isinstance(a, dict) or set(a) != {"axis", "degrees"}:
                    raise ValueError
                x, y, z = a["axis"]
                if not all(
                    type(v) in (float, int) and isfinite(v) for v in (x, y, z, a["degrees"])
                ):
                    raise ValueError
                length = hypot(x, y, z)
                if not length or not isfinite(length):
                    raise ValueError
                x, y, z = x / length, y / length, z / length
                angle = radians(a["degrees"])
                c, s = cos(angle), sin(angle)
                d = 1 - c
                item = row.copy()
                del item["axis_angle"]
                item["rotation"] = [
                    [c + x * x * d, x * y * d - z * s, x * z * d + y * s],
                    [y * x * d + z * s, c + y * y * d, y * z * d - x * s],
                    [z * x * d - y * s, z * y * d + x * s, c + z * z * d],
                ]
                graph[group][name] = item
            except (ValueError, TypeError, OverflowError):
                errors.append(
                    f"{group}.{name}.axis_angle needs one nonzero XYZ axis and degrees instead of rotation"
                )
    if errors:
        raise ValueError(" | ".join(errors))
    return graph


def inspect_graph(graph):
    issues = []
    groups = {}
    for key, limit in LIMITS.items():
        rows = graph.get(key, {})
        if not isinstance(rows, dict) or (not rows and key != "frames") or len(rows) > limit:
            issues.append(f"{key}: expected a map with {int(key != 'frames')}–{limit} entries")
        groups[key] = rows if isinstance(rows, dict) else {}
    used = set()
    frames = groups["frames"]
    for key, row in groups["occurrences"].items():
        if not isinstance(row, dict):
            issues.append(f"occurrences.{key}: expected object")
            continue
        if not isinstance(row.get("part"), str) or row["part"] not in groups["parts"]:
            issues.append(f"occurrences.{key}.part: unknown part")
        if "origin" not in row:
            issues.append(f"occurrences.{key}.origin: required")
        name = row.get("frame")
        path = set()
        while name is not None:
            if (
                not isinstance(name, str)
                or name not in frames
                or not isinstance(frames[name], dict)
                or name in path
            ):
                issues.append(f"occurrences.{key}.frame: unknown or cyclic frame {name}")
                break
            used.add(name)
            path.add(name)
            name = frames[name].get("parent")
    issues.extend(f"frames.{key}: unused" for key in sorted(frames.keys() - used))
    return {"usage": {k: len(v) for k, v in groups.items()}, "limits": LIMITS, "issues": issues}

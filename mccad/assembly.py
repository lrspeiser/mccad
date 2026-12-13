"""Compose repeated subassemblies while sharing definitions across all their instances."""

from copy import deepcopy


def install(destination, component, prefix, instances):
    """Insert one graph under each named frame in instances. Both graphs use mm."""
    if any(g["unit"] != "mm" or g["version"] != "model.v1" for g in (destination, component)):
        raise ValueError("compose normalized model.v1 graphs in mm")
    if not instances:
        raise ValueError("at least one instance is required")
    tables = {"features": {}, "parts": {}, "occurrences": {}, "frames": {}}

    def put(table, key, value):
        if key in destination.get(table, {}) or key in tables[table]:
            raise ValueError("duplicate assembly name " + key)
        tables[table][key] = value

    for feature, definition in component["features"].items():
        node = deepcopy(definition)
        for field in ("stock", "tool", "left", "right"):
            if field in node:
                node[field] = prefix + node[field]
        put("features", prefix + feature, node)
    for part, definition in component["parts"].items():
        put("parts", prefix + part, definition | {"body": prefix + definition["body"]})
    for name, pose in instances.items():
        put("frames", name, deepcopy(pose))
        for frame, local in component.get("frames", {}).items():
            parent = name + "_" + local["parent"] if local.get("parent") else name
            put("frames", name + "_" + frame, deepcopy(local) | {"parent": parent})
        for key, local in component["occurrences"].items():
            frame = name + "_" + local["frame"] if local.get("frame") else name
            put(
                "occurrences",
                name + "_" + key,
                deepcopy(local) | {"part": prefix + local["part"], "frame": frame},
            )
    for table, rows in tables.items():
        destination.setdefault(table, {}).update(rows)

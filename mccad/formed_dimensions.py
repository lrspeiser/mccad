"""Editable scalar dimensions for advanced native features."""

FIELDS = {
    "revolve": {"angle_deg": "deg"},
    "sweep": {"radius": "mm", "inner_radius": "mm"},
    "draft_extrude": {"z": "mm", "height": "mm", "taper_deg": "deg"},
    "sheet_bend": {
        "width": "mm",
        "thickness": "mm",
        "inside_radius": "mm",
        "first_flange": "mm",
        "second_flange": "mm",
        "angle_deg": "deg",
        "k_factor": "ratio",
    },
    "sheet_fold": {"width": "mm", "thickness": "mm"},
}

FOLD_SECTIONS = {
    "flanges": {"flange_length": ("length", "mm")},
    "bends": {
        "bend_radius": ("inside_radius", "mm"),
        "bend_angle_deg": ("angle_deg", "deg"),
        "bend_k_factor": ("k_factor", "ratio"),
    },
    "holes": {
        "hole_offset": ("offset", "mm"),
        "hole_across": ("across", "mm"),
        "hole_radius": ("radius", "mm"),
    },
}


def dimensions(feature):
    if feature["op"] == "loft":
        return [
            {"name": key, "value": section[key], "unit": "mm", "section": i}
            for i, section in enumerate(feature["sections"], 1)
            for key in ("z", "radius")
            if key in section
        ]
    rows = [
        {"name": key, "value": feature[key], "unit": unit}
        for key, unit in FIELDS.get(feature["op"], {}).items()
        if key in feature
    ]
    if feature["op"] == "sheet_fold":
        rows.extend(
            {"name": name, "value": entry[key], "unit": unit, "section": index}
            for collection, fields in FOLD_SECTIONS.items()
            for index, entry in enumerate(feature.get(collection, []), 1)
            for name, (key, unit) in fields.items()
        )
    return rows


def update(feature, operation, *, length_scale=1):
    entry = next(
        (
            row
            for row in dimensions(feature)
            if row["name"] == operation.dimension and row.get("section") == operation.section
        ),
        None,
    )
    if entry is None:
        raise ValueError(
            f"FEATURE_DIMENSION: {operation.dimension} does not identify an editable field"
        )
    value = operation.value
    unit = value.unit if value.unit in {"deg", "ratio"} else "mm"
    if unit != entry["unit"]:
        raise ValueError(f"FEATURE_DIMENSION_UNIT: {operation.dimension} requires {entry['unit']}")
    adjusted = value.mm() * length_scale if unit == "mm" else value.value
    if operation.section is None:
        feature[operation.dimension] = adjusted
    elif feature["op"] == "sheet_fold":
        collection, key = next(
            (name, fields[operation.dimension][0])
            for name, fields in FOLD_SECTIONS.items()
            if operation.dimension in fields
        )
        feature[collection][operation.section - 1][key] = adjusted
    else:
        feature["sections"][operation.section - 1][operation.dimension] = adjusted

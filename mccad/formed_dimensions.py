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
}


def dimensions(feature):
    if feature["op"] == "loft":
        return [
            {"name": key, "value": section[key], "unit": "mm", "section": i}
            for i, section in enumerate(feature["sections"], 1)
            for key in ("z", "radius")
            if key in section
        ]
    return [
        {"name": key, "value": feature[key], "unit": unit}
        for key, unit in FIELDS.get(feature["op"], {}).items()
        if key in feature
    ]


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
    target = feature if operation.section is None else feature["sections"][operation.section - 1]
    target[operation.dimension] = value.mm() * length_scale if unit == "mm" else value.value

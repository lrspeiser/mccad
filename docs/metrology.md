# Exact geometry measurements

Outpace can measure a native revision or a signed, checked STEP assembly. An agent can list its occurrences, select a face or edge, inspect named native connectors and project interfaces, measure the result and send a signed report to the Mac viewer.

[Watch the fixture measurement](../examples/milestones/37-metrology.mp4) · [Download the STEP, editable project and measurements](../examples/metrology-fixture.zip)

## Find and measure geometry

Start with a pinned source.

- Native CAD uses `{"kind":"native","project":"measured-fixture","revision":"<accepted revision>"}`.
- Exchange CAD uses `{"kind":"exchange","handle":"<checked assembly edit or export handle>"}`.

1. Call `geometry_query` with the source, an occurrence and a kind. Use `face`, `edge`, `vertex`, `occurrence`, `connector`, `interface` or `feature`. Occurrences and project interfaces can be listed without an occurrence argument. Face, edge and vertex queries can include a world-space `at_mm` coordinate and a `snap_mm` radius. The result reports the closest candidates, their snapped points and whether the pick is unique. Named features describe design history. Exact measurements use the explicit geometry or a datum.
2. Pass the returned references to `geometry_measure`. The source identity is checked against each reference. Supply a `point_mm` operand to use a fixed assembly coordinate. Several reads can be made in a single call. Optional `min_value` and `max_value` checks apply to scalar measurements. Set `publish: true` to save the report, STEP and GLB together and get a handle for `desktop_present`.
3. For an edited design, call `reference_resolve` with the old source, new target and old reference. A uniquely matching analytic face, edge or vertex keeps the same local fingerprint and gets a new source identity. Named entities can match by their declared ID. If exact identity is unclear, the tool returns candidates for review. Select the geometry on the new revision before measuring or applying an edit.

| Metric | What the result measures |
|---|---|
| `distance` | The shortest distance between the trimmed selected shapes or an explicit point. The report includes witness coordinates when the kernel resolves the distance. |
| `angle` | The unsigned angle from 0° to 90° between analytic axes or normals. |
| `axis_offset` | The shortest distance between two parallel supporting axes, for example two bore centerlines. |
| `radius` | The analytic radius and diameter of a circular edge, cylindrical face or spherical face. |
| `bounds` | Axis-aligned extents and size in the assembly frame. |

The checked STEP is reopened before a geometry query. OCCT provides the exact-shape distance and witness calculation. A reported zero distance requires a separate contact or interference check when distinguishing touching solids from overlap matters. Use `assembly_check_fit` for that decision. Measurements use millimetres and degrees. Geometry fingerprint matching covers the supported analytic shapes and can require review after a change. [Open CASCADE distance operator](https://dev.opencascade.org/doc/refman/html/class_b_rep_extrema___dist_shape_shape.html)

## Measure from the Mac viewer

Open a build from an accepted native revision. Click an occurrence to measure bounds with the desktop MCP tool `viewer_measure_selection`. A click on the model also shares a world-space point. Request a face, edge or vertex and the tool resolves it against exact CAD. The built-in chat pane also exposes geometry lookup and measurements on the revision attached to the turn. The viewport hit is a starting point for the exact query. The tool reports ambiguous picks and asks for a static accepted pose when a movement preview is active.

For a published measurement review, select a row in **Checks** to highlight its occurrences and draw the exact distance witnesses on the model. Imported STEP is supported through the headless query and measurement tools. This first pass covers analytic identities and named datums. Persistent references across arbitrary feature replacement, general surface tracking and tolerance stacks remain open.

## Reproduce the example

```sh
uv run python -m examples.metrology_review --output /tmp/mccad-metrology
```

The two sensor mounting plates initially have 9 mm of clearance against a 12 mm requirement. Reducing plate width from 66 to 60 mm restores 15 mm of gap. Outpace carries the 6 mm bore reference onto the new revision and identifies multiple candidates for the changed top face. The resulting STEP reopens as two valid solids, and its independently calculated plate separation matches the reported distance.

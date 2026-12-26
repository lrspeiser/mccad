# Model revolved, swept, lofted, drafted and bent parts

Outpace builds these features as native solids. An agent can edit selected dimensions, preview the exact result, compare interference and clearance, and export the accepted revision. The Mac feature inspector reads the same dimension fields and submits changes through the same preview workflow.

[Watch the probe-seat fixture](../examples/milestones/44-formed-fixture.mp4) · [Download the STEP files, flat DXF and editable project](../examples/formed-fixture.zip)

## Native feature inputs

| Feature | Inputs and checks |
| --- | --- |
| `revolve` | A simple polygon of radius and height pairs, an axis origin, and a turn angle up to 360°. The profile stays on one side of the local Z axis. |
| `sweep` | A circular or tubular section and a 3D path of lines and three-point circular arcs. Adjacent segments join tangentially. An arc has room for the outer section radius. The kernel checks sweep validity and section area times path length. |
| `loft` | Two to twelve parallel sections at increasing heights. All sections are circles, or all are simple polygons with matching vertex count and winding. Polygon vertices correspond by index. Choose ruled or smooth transitions. |
| `draft_extrude` | An XY polygon, starting height, extrusion length and signed draft angle. Positive draft narrows the top cap. |
| `sheet_bend` | Two straight flanges joined by one straight bend. Specify width, thickness, inside radius, flange lengths from tangent points, bend angle and K-factor. A terminal bend feature generates a folded STEP and a flat DXF. |
| `sheet_fold` | A strip with parallel signed bends, straight flanges and round holes. Terminal parts export folded and flat STEP, a layered DXF and a bend table. [Sheet fold workflow](sheet-fold.md) |
| `intersect` | Two native solid feature IDs. The common region must be one valid solid. Subsequent features can use it as a new body. |

The [typed model schema](../contracts/model.json) includes the complete fields. The engine uses OCCT through CadQuery for exact solid construction and STEP export. [CadQuery modeling operations](https://cadquery.readthedocs.io/en/stable/free-func.html) · [OCCT loft sections and wire correspondence](https://occt3d.com/dev/doc/refman/html/class_b_rep_offset_a_p_i___thru_sections.html)

## Edit and export

1. Read `model_tree` for dependencies and editable fields. Use `feature.dimension` in `feature_plan` or `change_preview`, with the feature ID, dimension name and typed value. Loft controls use a one-based `section` plus `z` or `radius`. Lengths accept millimetres, inches or microns. Angles use `deg`, and the K-factor uses `ratio`.
2. Use `change_commit` to approve a checked preview. Compare alternatives with `viewer_compare`. Use `assembly_check_fit` at the accepted revision to measure support or clearance independently of the preview's interference check.
3. Build or retrieve the signed revision. The package carries native source, assembly and per-part STEP, and for terminal sheet bends, `flat-<part>.dxf` and `flat-patterns.json`. The DXF has a closed `CUT` outline and a separate `BEND_UP` centerline. The builder reopens the DXF to check units, outline and line placement.

For a single bend, the flat length is the two tangent flange lengths plus the bend angle in radians multiplied by the inside radius plus K-factor times sheet thickness. The K-factor is a declared process assumption. The sheet-fold layout handles holes in straight flanges. Cross-axis bend reliefs, process-specific bend tables and press-brake qualification remain open. [Sheet-metal bend allowance formula](https://help.solidworks.com/2026/english/SolidWorks/sldworks/c_K_Factor.htm)

## Replay the fixture

```bash
uv run --extra fea python -m examples.formed_fixture /tmp/mccad-formed
```

The fixture goes from a blank project to five solids. The initial insertion puts an oversized lofted guide inside the revolved seat, blocking commit. Two section-radius edits produce a 0.25 mm nominal radial gap and approximately 0.232 mm minimum clearance at the sloped shoulder. The replay compares the reopened volumes of all five STEP parts with analytic expectations, verifies the flat bend DXF and saves the accepted native history.

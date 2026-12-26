# Repair imported CAD geometry

Outpace can sew a bounded set of imported faces into one solid or repair a damaged or inward-oriented solid. The original import stays available under its source digest. Each candidate has a signed report, a review model and independently reopenable AP242 STEP.

[Watch the seam repair](../examples/milestones/41-cad-heal.mp4) · [Download both STEP files and the evidence](../examples/cad-heal-fixture.zip)

## Review a repair

1. Upload and import STEP, IGES or BREP. Record the exact occurrence IDs from `cad_import` or `assembly_revision`. Choose an installed `source` digest or a signed edit `base` handle.
2. Call `cad_heal` with `method`, `targets`, and a requested `tolerance_mm` from 0.000001 to 0.05. Use `sew_closed_shell` to close a skin whose existing faces meet within the requested tolerance. Use `repair_solid` for a solid whose orientation or boundary representation fails the check. The default `selected` scope preserves other placements of the same definition. A `shared_definition` repair updates all occurrences of the selected definition.
3. Read `repair-report.json` with `artifact_read`. It records changes to shape type, validity, bounds, area, solid volume where applicable, face and edge counts, maximum BREP tolerance, and sampled boundary movement. It also records the affected IDs and finish mapping. A rejected repair has a signed report and a `repair_blocked` result. `issue_list` exposes the affected occurrences and the source of each blocker.
4. Open a successful candidate in the Mac viewer with `viewer_open`, or compare it against its source with `viewer_compare`. Inspect its repair and interference evidence. Use `assembly_revision` to inspect its occurrence paths, names and transforms, and `cad_validate_exchange` for a fresh STEP readback. Pass the handle as the `base` to `assembly_edit` or `cad_export` to continue from the repaired geometry. The candidate is marked `review_only`.

The HTTP route is `POST /v2/cad/heal`. Workspace permissions and the private team editor role apply as they do for assembly edits. See the [HTTP contract](openapi.json) and [file exchange workflow](assembly-edit.md).

The first pass keeps the source face count, bounds total area and solid volume change to 0.1%, and checks exact boundary distances at vertices and three points per edge in both directions. Thicker gaps, missing faces, self-intersections that require new surfaces, and ambiguous finish mappings require manual review. The sampled check leaves continuous surface-deviation certification open. The repair uses [OCCT's shape fixer](https://occt3d.com/dev/doc/refman/html/class_shape_fix___shape.html) and [shell sewing](https://occt3d.com/dev/doc/refman/html/class_b_rep_builder_a_p_i___sewing.html).

## Replay the inspection fixture

```bash
uv run --extra fea python -m examples.cad_heal_demo /tmp/mccad-cad-heal
```

The fixture contains a closed base and two copies of a bored collar with a 4 μm seam. At 1 μm the repair reports open edges. At 10 μm the shared collar becomes a valid solid in both placements. The checked STEP keeps the placement, name and sampled finishes of both collars. Gmsh imports one solid before healing and three afterward and independently checks the final volume against the Outpace readback.

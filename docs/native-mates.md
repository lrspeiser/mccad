# Mate parts in a native assembly

[Watch the sensor guard replay](../examples/milestones/25-native-mates.mp4) · [Download the editable project and STEP files](../examples/mated-sensor-guard.zip) · [Replay script](../examples/native_mates.py)

The guard uses named part connectors, one fixed stop, a hinge and a slider. The hinge moves the arm and its nested sensor pod together. A fixed check identifies a connector that misses by 1 mm. The solver also rejects a 120° position beyond the declared hinge limits.

At 45°, the arm intersects the original stop by 217.2 mm³. Moving the stop's connector clears the same pose in the exact preview. The selected configuration uses a 90° hinge and a 7 mm slider extension. It has 31 mm of clearance from the arm to the stop and 0.5 mm from the arm to the sensor head. The checked STEP carries four solids and the nested group placements.

## Define and edit mates

Add reusable `connectors` to native parts and `mates` to the model. A connector is a part-local origin and proper rotation matrix. Each mate connects two occurrences through named connectors. Its local Z axis defines hinge, slider and concentric motion. Prepared connector orientations determine whether part faces meet or face one another. See the [model schema](../contracts/model.json) for the fields and [the replay](../examples/native_mates.py) for a complete authored example.

| Joint | Exposed coordinates |
|---|---|
| Fixed | No motion coordinates |
| Hinge | Rotation about Z in degrees |
| Slider | Translation along Z in length units |
| Concentric | Rotation and translation along Z |
| Planar | X and Y translation and rotation about Z |

Use `assembly.connector.set` to change a part datum, `assembly.mate.set` to add or replace a relationship, `assembly.mate.drive` to change its coordinates, and `assembly.mate.remove` to remove a relationship. Coordinate limits are inclusive. Occurrences without a driving mate keep their authored placements. The solver follows a directed tree of driven occurrences and rejects redundant drivers and cycles. A fixed `check_only` relationship compares two resolved connector poses at the requested configuration.

In the Mac inspector, select **Mates** and click a position. **Check preview** rebuilds and checks the candidate before approval. Select a distance result in **Checks** to highlight both occurrences. Materialized mate relationships and positions remain editable in a portable .mccad project.

| Operation | MCP | HTTP |
|---|---|---|
| Read nested occurrences, named connectors and poses | `assembly_tree` | `POST /v2/assembly/tree` |
| Solve a draft edit and report motion coordinates or contradictions | `assembly_solve` | `POST /v2/assembly/mates/solve` |
| Preview an exact assembly build | `assembly_mate_plan` | `POST /v2/assembly/mates/preview` |
| Approve the preview | `change_commit` | `POST /v2/changes/commit` |
| Measure distance and common volume for named pairs | `assembly_check_fit` | `POST /v2/assembly/fit` |

The checks apply to the requested poses. Closed-loop mechanisms, associative connector selection, continuous travel from native mates, and tolerance stacks remain open. Existing [motion analysis](motion.md) supports separately defined travel cases.

```sh
uv run --locked python -m examples.native_mates out/sensor-guard
.tools/film/bin/python -m examples.film.native_mates \
  out/sensor-guard out/sensor-guard/replay.mp4
```

## Independent assembly review

Outpace screens multi-part previews by reopening the exported STEP. In chat, ask “Does everything fit?” or select **Check and preview a fix** on a flagged preview. A correction is a separate proposal. Apply it only after reviewing the evidence and remaining uncertainties.

For an external MCP client, call `assembly_verify` with `{"request":{"handle":"<signed CAD handle>"}}`. This read-only tool measures the exported solids and reports the STEP digest, contact groups, positive-volume intersections, possible alignment offsets and orientation questions. It needs no reference model. The app also exposes the result to the design agent through `inspect_design_goals`. New native previews include a signed `assembly-verification.json` with pair measurements.

- Check a proposed shift against the dimensioned view, datum or mate. Multiple concentric features may fit more than one location. A symmetric race can appear reversed without changing the mating surface.
- The contact graph uses 0.05 mm proximity. The screen bounds work to 96 solids, 16,000 faces and 480 nearby pairs. A skipped or unresolved intersection does not count as clear. Small gaps, deliberate fits and environment objects can require review.
- Rerun on the new handle. Compare the same named pairs through `assembly_check_fit` when a native revision is available. Verify motion and manufacturing tolerances separately.

# Measure rollers and compare guides

[Watch the CAD measurement](../examples/milestones/86-roller-survey.mp4) · [Compare the same loads](../examples/milestones/87-roller-table.mp4) · [Contact model and limits](spatial-contact.md) · [API schemas](openapi.json)

The 0.19.21 development engine can replace an assumed drive surface with a set of parallel rollers measured from a STEP assembly. The tools run through local MCP, the Mac preview's MCP process, authenticated HTTP and the team gateway.

The [recovery and redesign tools](roller-recovery.md) add angled wheels, selected installed surfaces, speed schedules, assembled clearance checks and trial replay to the workflow.

## Try a six-roller table

Use the checkout with Rust, uv, FFmpeg and ffprobe installed. Choose new output paths.

```sh
cargo build --release --locked
export MCCAD_OUT="$PWD/out/table-work"
uv run --locked --extra tracking --extra arena python -m examples.roller_table out/table
uv run --locked --extra tracking --extra arena python -m examples.prototype_review \
  examples/lid-test.mp4 out/table/table.json out/table-results \
  --workspace "$MCCAD_OUT" --step out/table/table.step
```

The first command after setup builds a STEP with five lower rollers and one upper roller. It imports that file and writes its occurrence IDs to the study configuration. The second command runs through stdio MCP. The 12 mm rollers have a 28 mm minimum opposing gap. A 30 mm sphere would require 2 mm of combined compression at the narrowest point. The synthetic clip provides timing stations. It does not record the hypothetical roller table.

## Apply it to a different product

1. Use `artifact_register` and `cad_import` to import a STEP. Identify the installed roller occurrences using `assembly_review`. Check the model revision, source units, part names and placements. Instance IDs are specific to that source.
2. Call `roller_survey` or POST `/v2/roller/survey` with the STEP digest as `source`, the product's `diameter_mm` and a list of `rollers`. Each entry has an `instance`, a group label and a signed surface-speed `ratio`. The top of a positive roller travels downstream. A negative ratio drives the underside downstream. The CAD provides the geometry. Supply the motion assumptions separately.
3. Get a signed `transfer_3d` reference from the [prototype workflow](spatial-contact.md). This freezes the guide profiles, product model, gate, calibration and optional camera event. Keep the survey and reference in one workspace.
4. Call `roller_compare` or POST `/v2/roller/compare` with the reference `handle`, `survey_handle`, the proposed `origin_mm` at the bottom of the guides and two perpendicular unit vectors. The `across` vector points along the shafts, `forward` points toward the outlet and their cross product points up. The installed bank uses this frame without moving any shafts. A positive `wall_shift_mm` moves both walls downstream while leaving the exit and rollers fixed.
5. Describe the initial conditions with `layouts`. Each entry specifies its name, an array of product `centers_mm`, the common initial `velocity_m_s` and optional per-axis `jitter_mm` in assembly coordinates. Supply the operating points in `speeds_m_s`, the time limits, integration step and repeat count. A release overlapping a wall or another product is rejected. Initial compression at a roller is reported and limited to 10% of product diameter.
6. To compare with a recording, use a reference containing a registered event and pass its original `track_handle` plus the name of a `replay_layout`. The movie aligns each design's first exit with the start of the recorded interval. A case with no exit uses time zero. This comparison does not infer the prototype's loads, commands or revision.

MCP wraps the request object in `{"request": {...}}`. HTTP accepts the fields directly. Retrieve the signed outputs via `artifact_read` and check their SHA-256 digests. Do not share signed workspace handles.

## Inspect the evidence

- **Measurement**   Read `measurements.csv` and `bank.json`. A contact land is the continuous round surface that touches the product. The largest complete exterior cylindrical face by area is selected. An optional `diameter_mm` selects a specific diameter within 0.05 mm. `min_land_mm` filters short flanges. The solver rejects ambiguous faces and bores. Check the land choice against `contacts.step`, `valid-bodies.step` when available, and `survey.mp4`. Individual valid faces may come from flagged parent bodies. They remain marked and excluded from the valid-body export. Pair clearances use overlapping axial spans and a separate minimum distance calculation on valid solids.
- **Fit**   `mounting.json` lists nominal pose intersections, centers of overlap volumes and unresolved pairs. `fit.mp4` shows the zero-offset case. The review STEP files contain contact cylinders and proposed guides. Other parts are hidden in these views but included in the static check. A blocked or unresolved proposal cannot be released on this evidence.
- **Motion**   The Rust solver integrates finite cylinders with independent torque-limited speeds, gravity, rotation, friction and local compression. This mode removes the generic bed and single drum. Only the selected lands and guide walls contact the products. Angled omnidirectional wheels, belts, brackets, actuation schedules and other surroundings need independent modeling. The bare control removes both guide walls. It is not a simulation of every installed part.
- **Outcomes**   Read `scores.csv`, `details.csv`, `trials.json` and `comparison.mp4`. Exits require a center crossing inside the declared gate and its support-height window. The simulation tracks exits by deadline, later exits, losses past bounds and objects remaining at the horizon. Each wall option sees identical loads and material perturbations. Grouped resampling and a half-step rerun measure numerical and scenario sensitivity. A loaded quiet period only counts as a resumed interval when it is bounded by exits. An observed camera pulse is a different measurement.

Always compare successful transfers as well as failures. If every design blocks the approach or misses the recovery, revisit the registration, missing contacts and motor history before optimizing the wall.

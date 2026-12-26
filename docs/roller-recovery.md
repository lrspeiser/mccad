# Investigate a feed interruption

[Continuous drive and a stop](../examples/milestones/88-drive-interruptions.mp4) · [Guide search](../examples/milestones/89-guide-clearance.mp4) · [Build the six-roller example](roller-bank.md) · [Request schemas](openapi.json)

An agent can ask whether a loaded line ever restarts on its own, try a motor intervention, then test new rails without that intervention. These tools use the installed STEP revision and the existing soft-sphere solver. The synthetic 30 mm example uses identical inputs on a small roller table. It makes a useful negative control since the table already clears its loads without a guide in the validation cases.

| MCP tool | HTTP POST | Output |
|---|---|---|
| `roller_recovery` | `/v2/roller/recovery` | Measured wheel placement, solver inputs, matched interventions, event table and movies |
| `roller_redesign` | `/v2/roller/redesign` | Rail search, assembly checks, individual and context STEP files, independent validation, loss and benefit replays |
| `roller_replay` | `/v2/roller/replay` | A continuous-drive trial at successively smaller solver steps, with optional paired guide comparison |

These tools run on the local server, the development Mac engine and the team gateway. Use the same workspace for upstream results. MCP takes a `request` object and HTTP accepts its fields directly. Pass signed handles privately. Retrieve results through `artifact_read` and verify their hashes. Each study publishes a settings file with upstream run IDs and omits credentials. The films, meshes, paths through the machine and STEP geometry can contain private project data.

## Register a mechanism

1. Use [roller_survey](roller-bank.md) to measure the main drive bank. Choose its parallel cylindrical contact lands. Declare signed surface speed ratios and a product diameter.
2. Pass the survey handle to `roller_recovery`. Define `origin_mm`, orthogonal unit vectors `across` and `forward` and their right-handed normal for up. Orient the scene so gravity points down. Give initial product centers, jitter and velocity in assembly coordinates. A release is simultaneous. The local coordinate system applies to gate, region, queue and rail stations.
3. Supply `gate_mm` as [center X, downstream Y, half width, low Z, high Z]. A center beyond the downstream plane and inside the X and Z window counts once. A center outside `region_mm` is lost. `queue_mm` marks the region that must stay loaded between accepted exits. Use clean, crowded and offset loads. Verify the reference can feed a clean load before drawing conclusions.
4. For any auxiliary wheel, give the instance, a unique coaxial cylindrical feature diameter in `hub_mm`, a signed speed ratio and `free_axis` from 0 to 1. The measured axis has its largest component positive in assembly coordinates. Angular speed equals negative line speed times ratio divided by wheel radius. Confirm the sign at the actual point of contact. A value of 1 releases axial traction in the tangent plane. The wheel is a finite cylindrical envelope of sampled STEP points. Individual peripheral rollers and hub recesses are omitted.
5. List valid stationary solids in `boundaries`. The solver builds a bounding volume hierarchy over triangles and uses the nearest surface on each selected body at each contact. For deeply concave geometry, divide the contact region into distinct bodies if simultaneous contacts matter. Check for duplicate geometry and start outside solids. Static fit later evaluates the installed assembly independently of these selections.
6. Pass `material` with effective compliance, damping, sliding and rolling parameters or use the signed output of `material_identify` as `material_handle`. Optional `drive_samples` fit a zero-intercept slope between command and measured line speed. A speed fit gives no information on motor torque, delays or the operator command history. Check the provenance and residuals. Use [video_signals](prototype-studies.md) for aligned logs.

## Keep commanded and unforced events separate

Set a target `gap_s` or use `reference_handle` from a `roller_compare` with an event from the same survey. The registered observation movie additionally needs that study's original `track_handle`. A video occupancy interval and a simulated center crossing are different observables.

Use `programs` to compare explicit hypotheses. For example, the following snippet reverses after three seconds of simulation time following the first exit, then resumes forward drive 0.24 seconds later. All drives share the multiplier. A case with no first exit never triggers this schedule.

```json
{"programs":[{"name":"Reverse pulse","changes":[[3,-1.15],[3.24,1]]}]}
```

Outpace always runs continuous drive. Within each paired block, every arm shares loads, position jitter and material draws. Sliding friction and compression scale vary by ±30%, rolling resistance by ±35% and damping by ±20%. These are sensitivity ranges. Use `programs.csv` and `events.csv` for the arm and trial counts. A long wait may occur before any exit or at the end. A recovery needs a second exit after the loaded interval. The `matches` column uses the fine step and the supplied time tolerance. `stable_matches` requires a match for the same trial at both steps. Inspect `outcomes.json` for every exit, boundary loss, contact duration and peak force. The movie deliberately selects a close continuous case and a contrasting intervention when available. A timed restart is a test of the command, never independent validation of the observed cause.

## Search and verify

Use a recovery handle for `roller_redesign`. Each rail has increasing `stations_mm` of [local Y, minimum X, maximum X]. Set both X values equal to lock a station. All rails use a common bottom elevation, height and thickness. Specify a fit clearance and include zero in the lateral offsets. See [the complete example](../examples/roller_table.py).

The first proposal uses the midpoint of each range. The rest use seeded uniform draws rounded to 0.001 mm. The solver rejects conflicting release envelopes and duplicate shapes before ranking. It scores exits by the search horizon minus a loss penalty. Optional `wheel_scales` test signed multipliers of the auxiliary wheel speeds during training. Candidates rank by their worst improvement over each matching control, then total improvement, cleared loads, losses and capped time. Only shortlisted shapes undergo a CAD audit. The checked outlines have rounded ends and joints approximated by six straight chords per quadrant in STEP. The solver uses a continuous radius at the ends and bends.

A bounding box can prove separation. Close pairs require a valid body and an Open CASCADE distance or intersection result. Unknown pairs block export. Check `fit.json` for each tested offset, nearest body and whether a reported distance is a lower bound. STEP files are reopened and checked for validity, solid count and volume. Context files show rails and active envelopes. Actual surrounding parts are checked in the assembly library.

Freeze the shortlist, then evaluate it on fresh paired blocks at nominal wheel speeds and two solver resolutions. Use another signed recovery with different drive directions and locked stations to cross-check those directions. `scores.csv` counts exits by deadline and losses or remaining items through the full horizon. `breakdown.csv` separates speed and layout. `validation.json` stores the full trial records. The resampling interval uses 3,000 bootstrap draws over blocks and describes the sampled assumptions. It gives no field reliability guarantee. The screen requires improved exits at both resolutions, positive lower resampled gain, clean-load coverage and no deterioration in complete loads, single-load exits or aggregate losses across tested offsets. Check individual regressions even if the screen passes.

Call `roller_replay` with the recovery handle and zero-based trial index. Pass `design_handle` to use the design holdout and optionally select a CAD-clear `candidate`. The solver first checks the saved outcomes, then halves the original step up to three times within 120,000 integration steps per case. Read `resolution.csv` alongside the movie. A numerically sensitive apparent match remains inconclusive.

The system covers spherical products, selected rigid surfaces and a single outlet. It omits detailed material deformation, coupled drivelines, feedback controllers and continuing arrivals. Mounts, installation paths, moving clearances, loads and strength require separate checks. A cleared rail remains review geometry.

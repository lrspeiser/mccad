# Does a mechanism behave like the video?

[Watch the three-camera test](../examples/milestones/83-stereo-recovery.mp4) · [See a stacked load](../examples/milestones/84-spatial-transfer.mp4) · [Compare three drive configurations](../examples/milestones/85-roller-controls.mp4) · [Set up the recording](filming-mechanisms.md)

The 0.19.20 development engine can use early video measurements to screen a design change and check its predictions on later observations. These tools run in the local server, the Mac preview's MCP process and the authenticated team gateway. They return review artifacts. The public installer predates these features.

## Try both examples

Build the Rust engine in the checkout and install FFmpeg with ffprobe and libx264. Use new private output folders.

```sh
cargo build --release --locked
uv run --locked --extra tracking --extra arena python -m examples.contact_lab \
  --work out/contact-work --output out/contact-lab
uv run --locked --extra tracking --extra arena python -m examples.prototype_review \
  examples/lid-test.mp4 examples/round-goods.json out/round-goods \
  --workspace out/contact-work
```

The [lab example](../examples/contact_lab.py) draws three synchronized sensor streams, hides a marker, tracks the video pixels and compares reconstructed positions with the withheld coordinates. On the development machine the spatial error was 1.62 mm RMS across 114 of 120 frames. Only one view sees the marker for the remaining six frames, so Outpace reports them as unknown. The example also fits synthetic material data and screens 288 shaft, support, lever, stock and reduction combinations. Inspect `synthetic_check.json`, `material.json`, `designs.csv` and `drive.step`.

The [round-goods example](../examples/round-goods.json) reuses a synthetic timing clip for a proposed transfer of 30 mm spheres. The clip supplies straight-line passage times. The downstream bend, sphere shape, drive and load tests are hypothetical. Open `transfer_3d/stack.mp4`, compare `transfer_redesign/bed-check.mp4`, then inspect the STEP options and `scores.json`. Change the input geometry, scale and loads for your own product. Both commands accept `--exe "/path/to/McCAD.app/Contents/MacOS/McCAD"` to run through the Mac preview.

## Tool chain

Use [video tracking](video-tracking.md) followed by [guide observation and search](prototype-studies.md) to obtain the signed inputs for a transfer study. The lab's camera and mechanical tools also run independently. MCP wraps the fields in `{"request": {...}}`. Send those fields directly as JSON in an authenticated HTTP POST. See [OpenAPI](openapi.json) for the schemas.

| MCP tool | HTTP path | Inputs and outputs |
|---|---|---|
| `material_identify` | `/v2/material/identify` | Supply diameter, mass, indentation–force pairs, release–rebound heights, normal–sliding forces and normal–rolling forces. Select bench, simulation or synthetic provenance. Inspect residuals in `material.json`. |
| `transfer_3d` | `/v2/transfer/3d` | Use the `guide_study` handle and its original `guide_observe` handle as `passages`. Supply either `material_handle` or explicit assumed `material` values. Supply roller geometry and command assumptions. Read `fit.json`, `metrics.json`, `results.csv`, `model.json` and `trials.json`. |
| `stereo_reconstruct` | `/v2/stereo/reconstruct` | Provide two to five independent `video_track` handles, camera matrices and time offsets. Inspect `trajectory.json`, `xyz.csv` and the first 25 seconds in `stereo.mp4` when any positions are recoverable. |
| `transfer_redesign` | `/v2/transfer/redesign` | Start from a signed 3D comparison and bound radius, exposed height, position, surface speed ratio and torque. Read `selection.json`, `evaluation.json`, `controls.json`, `drive-pairs.json` and the STEP models. |
| `drive_redesign` | `/v2/drive/redesign` | Supply a motor operating point, loads, required reach, allowed speed error, stiffness, material properties and catalog options. Inspect rejection reasons, nominal solids and clearance checks. |

Read the returned handle with `artifact_read`, using the listed filenames and SHA-256 digests. Source handles must belong to the same workspace. A recording, measurement or STEP from an unrelated run cannot substitute for an upstream study. Keep private recordings, signed handles and event movies out of public repos.

## What to trust

**Measurements.** For a camera matrix P use pixel coordinates from the upright, scaled, registered reference image. For XYZ in millimetres, multiply P by [X,Y,Z,1] and divide its first two coordinates by the third. Positive depth points toward the scene. Use rectified, fixed cameras and a synchronized flash. Common time equals local video seconds plus `offset_s`. The first view supplies the sample grid. Identify one common marker per view with `track`, or use one isolated mark. Ambiguous, missing, behind-camera, weak-angle, poorly synchronized or inconsistent samples stay unknown. The tool neither calibrates unknown lenses nor invents depth from a single clip.

**Material response.** Use single-contact indentation in mm, mass in kg, force in N and rebound height above contact in mm. The fit uses a power law normalized at 10% diameter. Drop tests fit dissipation in the same integrator, and steady pulls give effective friction ratios. Between two equal spheres each side takes half the compression. This local approximation cannot predict internal strain, tearing, permanent set or changes in shape far from contact.

**Motion and contact.** The native CPU solver integrates gravity, translation, spin, nonlinear normal force, damping, regularized sliding, rolling resistance, finite walls, sphere pairs and a torque-limited cylindrical roller. The moving bed changes direction across the turn. The baseline allows overlapping bed and roller support. Controls also check a rectangular opening around the roller with 1 mm edge allowance. If roller mass is omitted its inertia uses the transported mass as a proxy. The model covers round loads on a planar bed with upright guides. Other geometries require another contact model. Histories store SI units, and the public input uses mm, seconds, N, N·m and diameter multiples where indicated.

**Prediction.** Early uninterrupted passages constrain effective transport speed, incoming speed and lateral motion. With assumed material they can also vary sliding and rolling coefficients. Up to 20 early and 20 later samples are scored separately. The fit records clipped entry offsets and missing predictions. The same modeled speed can fit several incompatible drive histories. Set `sensitivity_fits` up to 10 to replay near-optimal early fits within 10% of the lowest training loss on the same random draws. Compare matched groups of loads and the coarse and half-step results. Resampling describes modeled variation only.

**Failure and recovery.** To compare a specific interval, pass the original `video_track` as `track_handle`, the zero-based transfer `relation` and its event start as `event_s`. The tool extends the horizon, distinguishes ongoing backups from intervals between exits and rechecks the longest recovery at a smaller time step when possible. Read `extended.json` beside the recordings. The event movie aligns a measured interval with a simulated exit for comparison. An occupied image region and a simulated center crossing measure different events. Presence of a blockage alone does not validate the timing or mechanical cause. A tagged command window still needs independent drive telemetry for diagnosis.

**Redesign.** Each roller is screened with every guide, then shortlisted by exits, losses and capped time. A new set of paired trials evaluates the frozen choice. Unfinished and spilled items incur the deadline. The height sweep holds other drive settings fixed. Zero exposure removes the drum, while a zero target retains active speed control. The three-solid STEP options contain only the two guides and drum. Bearings, deck opening, mounts and tolerance stack remain separate. The independent drive screen checks static bending, torsion, bearing reactions, torque and speed, plus lever stiffness. Its four-solid STEP shows a shaft, two bearing envelopes and a bored lever. It omits retention hardware, gears, dynamic loads, fatigue and bearing life. No feasible combination means no STEP recommendation.

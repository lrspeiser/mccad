# Measure a mechanism, then try a design change

[Watch a linked fixture](../examples/milestones/80-registered-links.mp4) · [Review a synchronized log](../examples/milestones/81-telemetry.mp4) · [Compare three guide profiles](../examples/milestones/82-guide-trials.mp4) · [Download the synthetic linkage study](../examples/prototype-linkage.zip)

The 0.19.19 development engine connects STEP solids, video, telemetry and contact simulations through four tools. An agent can work through the Mac app’s MCP server or run the same tests headlessly. The public installer and the Brief picker predate this workflow.

## Try it with a product

Install FFmpeg and ffprobe with libx264 support and use uv from a checkout. The [recording guide](filming-mechanisms.md) covers camera position and lighting. Use new output folders and keep private footage and logs inside your workspace.

**Round items on a transfer table.** The [sample recording](../examples/lid-test.mp4) shows synthetic green lids moving through two timing stations. The proposed downstream turn is supplied in the [example configuration](../examples/lid-guide.json). Run the full MCP chain with

```sh
uv run --extra tracking --extra arena python -m examples.prototype_review \
  examples/lid-test.mp4 examples/lid-guide.json lid-results
```

In `guide_observe`, watch `crossings.mp4`. In `guide_study`, review `prediction.mp4` for the timing check and `compare.mp4` for the wall comparison. Open the paired wall STEP models, check the measured openings in `summary.json` and read the simulation assumptions below. The synthetic film tests timing along the straight section. It supplies no physical validation for the proposed bend.

**Two articulated parts.** Create a new synthetic fixture and log, or unzip the sample archive and use the second command to replay it.

```sh
uv run --extra tracking python -m examples.rig_review fixture-work fixture-results
uv run --extra tracking python -m examples.prototype_review \
  bench.mp4 linkage.json review --step mechanism.step
```

Outpace finds seven fixed datum holes in the video and matches them to the STEP base. Two colored marks per link define the moving poses. The synthetic log contains a one-second slowdown at 2.10 s, a clock offset, clock drift and a dropout. Check `rig.mp4`, `observed.step`, `signals.mp4` and `aligned.json`. The scripted marker loss should leave six follower samples unavailable. This checks recovery of programmed motion under controlled imaging conditions.

**Your own product.** Inspect a recording with `uv run --extra tracking python -m examples.track_video take.mov frames --step assembly.step`. Omit the STEP for an object transfer study. Use the upright inspection frames and occurrence IDs in `frames` to set up the JSON file. Replace all camera, part and test settings from the examples. A matching digest prevents accidental use of an old fixture configuration. Pass `--exe "/path/to/McCAD.app/Contents/MacOS/McCAD"` for the development app or `--workspace PATH` for an isolated local project.

## API and MCP

[Tracking basics and upload protocol](video-tracking.md) · [OpenAPI schemas](openapi.json) · [MCP inventory](mcp-hooks.md)

| MCP | HTTP POST | What the operation needs |
|---|---|---|
| `video_rig` | `/v2/video/rig` | Registered clip, matching imported STEP, fixed occurrence, hole radius and marked bodies |
| `video_signals` | `/v2/video/signals` | Signed `video_rig` or `video_track` handle, channel, clock ties and telemetry samples |
| `guide_observe` | `/v2/guide/observe` | Signed `video_track` handle, two station centers, strip width, piece diameter and time split |
| `guide_study` | `/v2/guide/study` | Signed `guide_observe` handle, starting wall paths, thickness, height, turn location and test conditions |

Wrap tool arguments in `{"request": ...}` for MCP. HTTP takes the payload directly. Files are available with `artifact_read` using the returned handle and file name. Use registered bytes in the same authorized workspace. The example client fills clip descriptors, source digests and handles, then verifies each downloaded file. In a team project the new actions use the editor role.

### Automatic registration and motion

Supply a front-facing view of a fixed planar reference with 5–18 asymmetric circular features of a known radius. Outpace extracts full circles from the STEP occurrence and detects dark circular marks. It searches for a unique correspondence under translation, rotation, uniform scale and the camera Y flip. It predicts each center using the other centers to check fit. Symmetry, missing holes or excessive residuals withhold the pose. The part IDs, build revision, nominal painted mark coordinates and colors are provided by the user or agent.

Each visible marker pair yields planar X, Y and yaw. Use distinct colors, a projected baseline of at least 12 pixels, minimal perspective and the same effective scale on every link. A parent listed earlier in the request defines a relative frame. `poses.json` contains both transforms and the marker midpoint. Angles wrap at ±180°. A missing parent invalidates its children. The STEP witness uses the fully observed sample with the largest sum of absolute relative rotations. Only selected solids are included. Depth, pitch, roll, joint forces and hidden motion remain unresolved.

### Telemetry

Use `provenance` to distinguish bench, simulated and synthetic samples. Each time tie has `video_s` and `log_s`. One tie estimates offset only. Two or more estimate clock rate as well. Reject nonmonotonic times and inconsistent clocks. Samples have increasing `t` in logger seconds, `command`, `speed` and `current_a`. Use matching joint and shaft conventions or convert gearing before import. The tool holds the command and linearly interpolates speed and current within `max_gap_s`. Longer gaps stay unknown. Use up to 30,000 log samples per call and a video window of at most 4,800 samples.

Choose `active_min`, `slow_max` and `high_current_a` for the actual controller and mechanism. A simultaneous slow and high-current reading is worth investigating. It cannot establish a specific failure. For angular speed, frame-to-frame angle differences amplify imaging noise. Inspect the frame rate and marker separation before interpreting the error. For an observation zone the report preserves visual target coverage and log state separately.

### Calibrating and comparing guides

1. A station line runs perpendicular to the vector from `entry_px` to `exit_px`. Each has the same half width. Measure a round item in the plane of motion. Use at least two crossings ending before `holdout_from_s` and one starting later. A passage requires continuous detections within the strip and apparent size bounds. Long occlusions and merged objects bias the retained sample.
2. Describe both guide wall **centerlines** in piece diameters. The entry point is the origin. Positive X runs toward the second station. Rotate this vector clockwise by 90° on the upright image to get positive Y. For a downward track Y points left on screen. The drive turns toward positive Y. The final exit test uses a piece center at or beyond `finish_y`, within `exit_half_width` of `outlet_x`. Crossing the second timing station and clearing the final exit are different events.
3. Outpace sweeps effective drive speeds and fits median training time. It predicts later passages from their starting offsets. Check `calibration.json` for skipped entries, measured and predicted times and lateral error in diameters. A poor timing match weakens the case for using simulation rankings to select hardware.
4. The solver perturbs the outer wall normal and smooths bends with both endpoints held fixed. It rejects self-crossings, restricted spacing and guide overlap throughout the supported starting envelope. Larger searches run in three worker processes. Up to 320 alternatives are supported, subject to the total simulation budget. Three seeded runs per load screen eligible shapes. Selection maximizes exits and then minimizes mean capped exit time. Non-exits cost the full deadline. The second alternative is deliberately different in shape.
5. Each finalist uses the same fresh cases with varied speed, grip, entry, approach bias and turn point. Positive saved time means faster than the reference. The resampled intervals describe paired scenario variation. They exclude geometry, material and model-form error. The replay always shows the first held-back maximum-load case. The same case runs again at half the physics timestep. A post-test sensitivity check uses the fitted-to-observed time ratio, bounded to 0.25–1.5, with both fixed and adjusted deadlines. This reuses the later footage and is exploratory.
6. The STEP exports contain two unmounted walls extruded in millimeters. Outpace reopens the solids and checks count, volume, validity and minimum spacing. The video overlay uses the supplied scale and projected layout. It is a visual check of the assumed geometry. Supply independent manufacturing dimensions before fabrication.

The MuJoCo model uses planar translation and yaw of unit-mass round pieces, capsule walls and a prescribed bed response. The model updates drive forces every 20 ms and normally integrates every 5 ms. `response_s`, `turn_x`, `blend_length`, `lateral_drive`, `residual_drive`, `lateral_bias`, `turn_jitter`, grip, placement envelope, spacing and loads are configurable. The XML files describe contact geometry. Initial positions, motion control, friction scenarios and exit removal are applied by the Python solver. Keep the complete settings and traces. Foam compression, vertical stacking, actual belt traction, control interruptions and structural deflection are outside this model. Do not treat the trial totals as independent measurements of reliability.

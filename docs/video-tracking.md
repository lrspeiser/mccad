# Compare a product video with its CAD

[Watch two machine slide tests](../examples/milestones/79-video-tracking.mp4) · [Download the synthetic clips, STEP models and results](../examples/video-carriage.zip) · [Filming checklist](filming-mechanisms.md)

For rotating links, clock alignment and new guide shapes, see [prototype studies](prototype-studies.md).

An agent can use the 0.19.18 development engine to answer two different questions.

* **Where does movement slow down?** Track parts through a conveyor, dispenser or sorting fixture. Compare the times an item is visible in each region with the cycle the user expects. A single camera can often locate a pause even when it cannot establish the cause.
* **Does the observed stroke agree with the design?** Track a distinctive marker on a sliding part. Register the view against the matching STEP assembly. Check how far the part moved, whether it moved sideways and whether the planned path intersects selected parts.

A person or agent chooses a reference view, target and test criteria. Outpace processes the frames automatically. The engine does not infer the correct product revision, control signals, part geometry behind a cover or the intended test from an arbitrary video.

## Try it locally

Install FFmpeg with ffprobe and the libx264 encoder. For example, on a Mac with Homebrew use `brew install ffmpeg`. From a checkout with uv, use the tracking extra. The first call creates a **new** private review folder.

```sh
uv run --extra tracking python -m examples.track_video take.mov inspection --times 0 2 5
```

Open `inspection/sheet.jpg`, then use a full-size `frame-00.jpg` to choose coordinates. Boxes are upright pixels in `[left, top, right, bottom]` order, origin at the top left, excluding the last row and column. The long edge defaults to 960 pixels, with smaller recordings kept at their original size rounded down to even dimensions. Use the same `long_edge` in both stages.

Save a file called `test.json`. These example boxes are for a 960 × 540 view of green parts on a bench. Replace them with the regions in your shot. For a quick visual test, `{}` compares each frame to an empty starting view.

```json
{
  "fps": 20,
  "reference_s": 0,
  "color": {"rgb": "#26b639", "hue_tolerance_deg": 14},
  "zones": [
    {"name": "Entry", "box": [90, 170, 190, 260], "threshold": 0.25},
    {"name": "Exit", "box": [590, 170, 690, 260], "threshold": 0.25}
  ],
  "transfers": [{"upstream": "Entry", "downstream": "Exit", "max_gap_s": 1.5}]
}
```

```sh
uv run --extra tracking python -m examples.track_video take.mov review --config test.json
```

Watch `review/annotated.mp4`. Each dot follows a distinct visible target. The trail shows recent detections. The bars show the fraction of each region covered by the selected mask. The vertical mark is the threshold. Orange intervals highlight conditions to investigate. For slower playback of selected ranges use another new folder and add `--window 2 5 --speed 0.5`. Repeat `--window` for chronological cuts. For a large study start with `--measure-only`.

The client uses MCP, keeps the registered inputs and signed packages in `~/.mccad/video-workspace` by default and checks downloaded SHA-256 values. Use `--workspace PATH` for an isolated study. Use `--exe "/path/to/McCAD.app/Contents/MacOS/McCAD"` for a development app built with these tools. They are available through the app's MCP server. The public installer and Brief attachment picker do not provide this workflow yet. The Mac build script includes OpenCV. It looks for local FFmpeg executables or can bundle an approved standalone pair supplied through `MCCAD_MAC_FFMPEG_DIR`.

## Choose a measurement

* Use `color` for distinctively colored items, or `template` with a small box around a unique high-contrast feature. Template matching assumes roughly constant scale and orientation. Without either field, film an empty reference view for background subtraction. Avoid shadows, reflections and moving backgrounds.
* Add `anchors` with boxes around textured fixed parts for small camera shifts. Optical flow and a robust similarity transform align them to the reference. For a locked camera, omit anchors. Add `roi` to restrict the object search. Zone coverage uses the entire box, independently of the filters for isolated objects.
* `min_area_px`, `max_area_px`, `min_roundness` and `max_step_px` reject implausible detections and associations. Repeated templates, crossings and overlapping silhouettes can break or confuse tracks. `occluder` accepts a separate color definition for known obstructions. An obscured zone or failed alignment yields unknown samples. Unmodeled obstructions can still cause errors.
* Set `min_samples` to reject single-frame flashes. A complete interval needs visible observations on both sides. The report varies each threshold by ±20%. Counts describe occupancy intervals. Several products touching can look like one interval. A reversing part can trigger the same region twice.
* Set `max_gap_s` to the longest acceptable time that the upstream region remains occupied with no downstream pulse. The test requires simultaneous visibility. It will miss an item that leaves the upstream region and stops between the two boxes. Use additional zones for longer paths. Set `active` on a transfer to a list of verified command windows such as `[{"start_s":2,"end_s":7}]`. Otherwise commands are marked unknown and idle periods may appear in the report.
* In `diagnosis.json` inspect `events[].upstream_motion`. It describes the longest continuous in-region track, including sample range, coverage and net image displacement. Missing motion is unresolved. A small net displacement can include rotation or reversals. Examine the replay and compare a successful cycle before proposing changes. Record the current and speed for the same clock range to distinguish drive problems from poor guidance. Compare several runs under the same load before changing a design.

## Register a translating part against STEP

Run `--step assembly.step` in the inspection stage to get `instances.json`. Each occurrence has its own ID. In the analysis stage pass the same `--step` and a `cad` object in the configuration. The full working examples in the zip include the clip and STEP digests. To regenerate both examples from solids and test both outcomes over MCP, run

```sh
uv run --extra tracking python -m examples.video_carriage ./slide-work ./slide-results
```

1. Film a single stroke from rest. Use a matching assembly revision and a marker fixed to one moving solid. The marker and all calibration points must lie in the same plane parallel to the STEP world XY plane. Record their coordinates in the assembly frame in millimeters. Keep the view fixed and correct lens distortion before measuring.
2. Select `moving` and the `obstacles` by occurrence ID. Explicitly set `same_revision` to true only after confirming the build. Set `start_marker_mm`, the intended XY vector `expected_delta_mm`, `tolerance_mm` and the estimated `marker_uncertainty_px`. The first four `landmarks` each contain `pixel` and `xy_mm`. Spread them around the whole stroke. Include at least one additional independent point to test registration.
3. Outpace requires a single continuous, unambiguous track inside the calibration region. It projects the peak position and compares axial and lateral travel with the stated tolerance. The estimate combines the independent check residual, marker uncertainty and image alignment residual. It excludes out-of-plane motion, physical compliance and lens model errors.
4. Check `travel.json` and open `observed.step` and `intended.step` together. These are pose witnesses for the mover and selected obstacles. Outpace intersects STEP solids at discrete points along the intended path and at the measured peak, then reads back the exported solids. A narrow interference can lie between samples. No-overlap results cover only the selected obstacles and sampled positions.

In the synthetic benchmark a stop occupies the last 30 mm of a 110 mm path. The programmed video reaches 80 mm. Outpace measures 80 mm from the images and detects positive common volume at the 82 mm sample on a 2 mm grid. The offset stop revision reaches 110 mm and clears the sampled path. This tests image recovery and CAD agreement on a controlled projection. It does not validate measurement accuracy on a physical slide.

## Tool sequence

| MCP name | HTTP operation | Inputs and returned evidence |
|---|---|---|
| `artifact_register` | `PUT /v2/uploads/video/{sha256}` for binary upload | Register the exact bytes. MCP takes `format: "video"`, size and SHA-256, then chunks up to 46,080 raw bytes as `data_base64` at `next_offset`. Use that same format, size and digest as the `clip` descriptor. |
| `video_inspect` | `POST /v2/video/inspect` | Supply `clip`, optional `long_edge` and up to 18 `times_s`. Read the contact sheet and frames. |
| `cad_import` | See [OpenAPI](openapi.json) | Register and import a STEP file in the same workspace before using its digest as `cad.source`. |
| `video_track` | `POST /v2/video/track` | Supply the configuration plus `clip`. Keep the signed handle. The report, observations, timing and optional CAD witnesses are separate artifacts. |
| `video_replay` | `POST /v2/video/replay` | Provide the tracking handle, optional `windows` in source seconds and `speed`. It verifies the source and evidence before producing a silent H.264 replay. |
| `artifact_read` | See [OpenAPI](openapi.json) | Read by handle and filename in chunks. Verify the final digest against the receipt. |

MCP wraps each payload in `{"request": ...}`. HTTP uses the payload directly. For a hosted workspace use an authorized editor and that workspace's upload mechanism. These calls accept registered bytes only. Keep original footage, outputs, receipts and handles in the intended private workspace.

Square-pixel MP4/MOV recordings can be up to one hour within the server upload limit (512 MiB by default). Samples use presentation time, resampled to 2–60 fps. Select an `interval` for long tests. Each analysis accepts 2–18,000 samples and each replay at most 20 minutes of output. Very short events may be missed, particularly with low source frame rates. Preserve the original recording.

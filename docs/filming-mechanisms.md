# Film a mechanism Outpace can check

**The most useful clip is one clean run and one failure from the same camera position.** Show the entire path from first contact to a confirmed exit. A prototype with one transparent wall often reveals more than an assembled robot. Label which walls, rollers, springs and dimensions differ from the release CAD.

[Compare an intake to CAD](intake-motion.md) · [See the roller test](../examples/milestones/77-coral-handoff.mp4)

For automatic measurements use the [video tracking guide](video-tracking.md). For a calibrated slide, add four points surrounding the stroke and an independent fifth check point. The manual annotation workflow below remains useful for edited recordings, pivot angles and views that are difficult to track.

## Choose the shot for the question

| Question | What to film | What remains unknown |
|---|---|---|
| Did the robot approach squarely and how long did it spend there? | Match-wide or driver view. Keep the robot, available pieces, traffic, and visible scoring events in view. | What happened behind the bumper. An approach alone does not establish pickup intent. |
| Did the roller reach the piece and return to its stop? | A locked side camera square to the arm. Include the whole arc, floor, hinge centers, roller axle, a fixed chassis mark and the piece. | Forces, current and belt slip without more evidence. |
| Why did a two-lane ball feeder stop? | A view straight down showing both lanes and their outlets, plus a fixed side view through a clear wall at the narrowing. Keep the loader out of the frame. | A ball disappearing behind a guide does not demonstrate delivery or a jam. |
| Did the motor turn while the object stopped? | A contrasting stripe on each visible roller end, a marked test piece and timing-aligned command, encoder, velocity and current logs. | A stripe can alias at speed. Use the logged encoder for RPM. |

## A recording checklist for the person at the bench

1. **Identify the run.** Start with the mechanism name, revision, trial ID, command, speed setting, piece type and expected outcome on a card. Include an empty cycle and one known rest angle. Preserve the original file and timebase.
2. **Lock the view.** Place a scale or two dots of known separation in the plane of motion. Mark the stationary pivot and a point far along the moving arm. For a floating top roller, also mark its bushing, axle and a reference on the carrying plate. Arrange marks with power off. Leave guards in place and keep operators and cameras outside travel.
3. **Look for blur.** Try 60 frames/s for deployment or 120–240 for fast contacts in bright light. Scrub a trial. If the event spans only one or two frames, increase capture rate. Avoid digital zoom, panning, rolling close-ups and edited slow motion. Keep the actual capture rate with the clip.
4. **Synchronize views.** Use a visible LED logged by the robot or a shared flash. Save voltage, current, desired and actual position, velocity and beam breaks against the same clock. State any offset between logs and frames.
5. **Repeat one change at a time.** Record a centered single piece, then left, right and angled entries. For a hopper, repeat at low, half and full fill. Start with five trials per condition and keep all outcomes. A few repeats expose failure modes but cannot establish match reliability.
6. **Show the recovery.** Keep recording for several seconds. Tag the first contact, last visible motion, confirmed receiver arrival, reversal or manual reset. Record unknown when the action is hidden. Do not infer a jam from an edit, an occlusion or one slow passage.

For a retrofit, record the original and the change with the same framing and settings. Keep a separate set of runs to test the revised prediction.

## How an agent can record observations

Use `robot_video_review` or POST `/v2/robots/video/review`. This tool accepts **frame annotations** from a person or a separate video analyzer. It does not open links, infer tracking or import private footage. Use one constant-rate take per request. For variable-frame-rate video first align events to actual presentation times and resample to a documented rate. Keep overlapping camera views as separate evidence for the same trial, never as duplicate attempts.

This synthetic request describes two known attempts. Pass it inside `request` for MCP or directly for HTTP.

```json
{
  "clip_id": "feed-A-03",
  "view": "oblique",
  "fps": 120,
  "trials": [
    {"event": "attempt", "start_frame": 24, "end_frame": 108, "continuous_visibility": true, "result": "received"},
    {"event": "attempt", "start_frame": 156, "end_frame": 250, "result": "unknown", "note": "Outlet hidden by loader"}
  ]
}
```

Only the first attempt contributes to the visible fraction. Describe that as one observed delivery and one unknown. `retry` and `intervention` each describe an unsuccessful attempt. Use `context` for activity with unknown intent. A different season's video belongs in context and must never be linked to a CAD run.

For a locked side view of the same stationary robot supply `motion` with a signed motion handle, `same_revision: true`, and `calibration` with the pivot pixel, reference mark pixel, known reference angle in the CAD frame and optional sign for the opposite side. A `deployment` trial with `continuous_visibility: true` can include the same mark's `stop_marker` pixel. Pixel coordinates start at the upper left. Keep the pivot and camera still. The result estimates the angle from the change in direction and compares it to the CAD endpoint. A radius mismatch with the reference rejects the measurement. The localization bound excludes lens, camera alignment and CAD-zero uncertainty.

The tool only measures the main angle. A rocker on a moving arm requires tracking relative to that arm. A ruler is useful for visual checks, but the tool does not convert arbitrary image distances into calibrated clearances.

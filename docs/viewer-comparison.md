# Side-by-side review in Outpace for Mac

Open an accepted revision or a signed preview and compare two designs in the same CAD coordinate frame. The comparison fits both models with one camera and keeps the views linked as you navigate. The inspector shows modeled mass, STEP solids, interferences, and the occurrences with a different definition or placement.

[Watch the fixture comparison](../examples/milestones/39-viewer-comparison.mp4) · [Download both preview STEP files and the accepted native project](../examples/viewer-comparison-fixture.zip)

## Open and inspect a result

1. Call `viewer_open` with `{"target":{"kind":"native","project":"comparison-fixture","revision":"<accepted revision>"}}` or provide `{"target":{"kind":"bundle","handle":"<signed preview handle>"}}`.
2. Open `viewer_context` with the returned `command` ID to confirm that the Mac viewer applied it. The context contains the displayed run, selected occurrence, current view and the two camera transforms when a comparison is active. The connector queues requests in the local workspace. The Mac app must open that workspace to acknowledge them.
3. Call `issue_list` with the signed handle to read recorded clashes, geometry or tolerance failures, and supported release diagnostics. A row includes its issue ID, affected named occurrences, an evidence file and a review action.
4. Call `viewer_highlight` with the same signed handle and the issue ID or named occurrences. Select `mode: "isolate"` to show only the specified occurrences, or `mode: "clear"` to restore them on that side. You can also click an occurrence or issue in the comparison inspector.

## Compare and style the views

Send `viewer_compare` a `baseline` and a `candidate` in the same format as the target above. The comparison retains the revision or preview on each side. For native models, signed feature fingerprints and placements identify changed occurrences. For checked exchange views, matching occurrences in the same imported assembly use their signed definition and placement evidence.

Use the **View** menu to fit, switch presets or show wireframe. The agent can call `viewer_set_view` with the displayed `run` and optional settings such as `{"preset":"top","projection":"parallel","display":"wireframe","section":{"axis":"y","at_mm":18,"keep":"lower"}}`. The camera, display style and section are shared across the comparison. A `hidden` list applies to the specified side. Use `"section":"off"` to clear the viewport cut. The section clips the displayed mesh. Use the [drawing workflow](shop-drawings.md) for a measured section or section DXF.

Create previews through the normal CAD editing tools and use `change_commit` to apply the reviewed candidate. You can close the comparison or open another result from the sidebar. The review tools leave the project revision history under the existing change and commit workflow.

## Reproduce the fixture review

Run a signed Outpace window in the test workspace, then run the replay against the same workspace.

```sh
MCCAD_OUT=/tmp/mccad-compare /Applications/Outpace.app/Contents/MacOS/McCAD
uv run python -m examples.viewer_review --output /tmp/mccad-compare \
  --app /Applications/Outpace.app/Contents/MacOS/McCAD --wait-for-viewer
```

The replay opens the accepted fixture, compares an 82 mm plate preview with a 60 mm repair, and highlights the two occurrences behind the **2,016 mm³** interference. It checks the shared camera and section through live receipts, applies the repaired preview, and reopens two valid STEP solids separated by **15 mm**. The exported project includes the original accepted design and its repair.

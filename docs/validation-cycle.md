# What changes when a design moves?

[Download the review files](../examples/validation-review.zip) · [Watch the 300-position search](../examples/milestones/65-placement-search.mp4) · [See all routes and request types](openapi.json)

These examples use Outpace 0.19.14 on the development branch. The public Mac download predates this work. The films are rendered from Outpace STEP files and computed records. Camera motion, callouts and grid fill order illustrate the results. The times in the films do not measure processing speed.

Start with `wires/selected-wired.step` in the archive. The orange slide in the film needs to move 30 mm without hitting the sensor cable. The requested position failed. The selected position moves 12 mm along X, preserves Y and passes the checks within the tested grid.

## Five reproducible experiments

| Film | Input and action | What the run established |
| --- | --- | --- |
| [62 · Preserve the interface](../examples/milestones/62-portable-checks.mp4) | [Transfer an editable tray](../examples/retained_checks.py) and try four edits | A 3 mm bore shift, an unreachable square recess and a 209.72 g plate each failed a different requirement. A 0.05 mm radial shift passed the 0.10 mm limit. |
| [63 · Wire a moving assembly](../examples/milestones/63-branch-travel.mp4) | [Three paired branches](../examples/branched_wiring.py), a fixed hub and two loads | The endpoints cleared. At 15 mm the slide overlapped the original cable by 150.80 mm³. The reroute added 45.70 mm per sensor conductor. A swapped pin map and a 3.25 A load on a declared 3 A branch failed separately from geometry. |
| [64 · Flip the same workpiece](../examples/milestones/64-indexed-machining.mp4) | [Run two setups](../examples/indexed_fixture.py) with opposed blind bores | The wrong Y coordinate and a clamp collision each blocked review. Correcting the coordinate and fixture cleared both. The final STEP was checked in the original part frame. |
| [65 · Try 300 slide locations](../examples/milestones/65-placement-search.mp4) | [Run a 15 × 20 grid](../examples/wiring_study.py) with four local CPU workers | 199 had static cable interference. Another 45 failed during motion. 56 passed. The run took 152.24 seconds and recorded zero worker errors. |
| [66 · Replay an old cut](../examples/milestones/66-machining-replay.mp4) | [Move a back-face bore](../examples/changed_machining.py) from X 60 to 46 mm | The top opening table did not change. The old operation gouged 84.82 mm³ and left 84.82 mm³ uncut. Repairing the cut returned the packet to review. |

These are nominal software tests. None uses measurements of the original robot. Sample material, stock, contact resistance, current limits, dimensions and fixture inputs are illustrative. No machine program was issued and no part was qualified.

## Try it from an agent

Use a clean output directory for each example. Run from a configured checkout with the CAD compiler and geometry environment. Every script communicates with a real stdio MCP process. Append `--executable "/path/to/McCAD.app/Contents/MacOS/McCAD"` to exercise a matching Mac build. Run the wiring study after the branch example, using the **same** wiring directory.

```sh
python -m examples.retained_checks review/tray
python -m examples.branched_wiring review/wires
python -m examples.wiring_study review/wires
python -m examples.indexed_fixture review/mill
python -m examples.changed_machining review/replay
```

For direct MCP calls, wrap inputs in `{"request": {...}}`. For HTTP POST, send the inner object with your bearer token. An external chat agent can get the scoped input schema from `agent_session_tool` by omitting `arguments`. Pass the same MCP request in `arguments` to run it on the attached revision.

| Action | MCP | HTTP POST |
| --- | --- | --- |
| Read and replace saved checks | `requirements_read`, `project_configure` | `/v2/requirements/read`, `/v2/projects/configure` |
| Build a cable tree on an accepted assembly | `harness_assembly` | `/v2/electrical/harness-assembly` |
| Check 2–6 indexed setups | `cam_sequence` | `/v2/cam/sequence` |
| Refresh reports including stored machining | `revision_recheck` | `/v2/revisions/recheck` |
| Retrieve signed reviews and diagnostics | `review_history`, `issue_list` | `/v2/review/history`, `/v2/review/issues` |
| Assemble a review packet | `fabrication_packet` | `/v2/release/packet` |
| Present a verified view in the local Mac app | `desktop_present` | Local desktop MCP only |

### After choosing a design

1. Promote a passing `native_grid.v1` trial with `study_materialize`. The maximum mass, pair gaps, part opening patterns and cutter diameters follow it into the preview. A tighter mass or gap bound wins. Conflicting patterns or cutters require an explicit specification change. Ranking targets remain preferences.
2. Use `change_commit` only after review. Read `design_checks` with `requirements_read`. Copy the entire specification when changing `settings.design_checks` in `project_configure`. Supplying this field replaces the whole set. Omitting it preserves existing checks. An empty specification is rejected.
3. Inspect `design-checks.json`, the associated STEP digest, `brief-checks.json` and any `issue_list` entries. A failed preview cannot be accepted through `change_commit`. The low-level source ledger can store unchecked designs. Use `revision_recheck` on them before relying on a result. Opening checks concern circular openings on the local top face. Cutter access measures planar reach.
4. Use `review_history` with `project`, `revision` and optional `branch`. Page with `before` set to `next_before`. The index records new native revision reviews, wiring reports, indexed machining and checked previews based on that revision. Old local workspaces and portable archives do not gain historical receipts retroactively. Missing or modified manifests count as unavailable. Use the returned handle for `issue_list`, `artifact_read` or `desktop_present`.

### Inspect an electrical failure

Call `harness_assembly` with `project` and `revision` to evaluate saved wiring. Add `wiring` for a trial. Supply occurrence-local connector centers, outward directions and two pins per terminal. Branch waypoints use assembly coordinates. Supply both the expected pin labels and the proposed physical mapping. The tree carries child loads upstream and measures each tangent route before calculating drop and loss. The passing example has six cuts totaling 571.40 mm, including 15 mm per wire of declared slack. Modeled loss is 0.232 W.

Open **Electrical** and click a run to highlight its swept envelope. Use **Show collision** to open the measured witness. An agent can do the same with the following desktop call.

```json
{"request":{"handle":"<signed wiring result>","scene":"travel_witness","highlights":["slide","wire_sensor"]}}
```

Use `scene: "default"` to reset. A trial prefixes its own files with `trial-`. The script removes that prefix in the download. Each STEP represents one swept envelope per paired cable. The mechanical mass excludes cables. Slack is included in the cut list only. Travel checks cover moving parts against stationary cables. Motion of connectors, dynamic flex, jacket deformation, branch protection curves, thermal behavior and connector retention remain separate tasks.

For the search, inspect `wires/slide-options.csv`. Each candidate ID names a directory under `trials/`. It contains a mechanical assembly STEP and its hash-linked checks. Workers evaluate the swept cable solids in memory. The chosen preview also exports cable geometry in `wires/selected-wired.step`. The objective sums absolute X and Y displacements divided by 4 and 2 mm respectively. The result applies to this grid and these constraints.

### Rebuild a machining review

Supply `setups` to `cam_sequence` or include the complete sequence under `machining` in a native `revision_recheck`. Orient the named face upward, then translate by `part_offset_mm`. Every setup uses the same pinned part and material. The simulation reopens the incoming workpiece between operations on different faces, carries the nominal and runout bounds and tests the new fixture setup. Use **Checks** to switch setups, or pass `scene: "setup_2"` to `desktop_present`. **Other project checks** reopens earlier results.

After changing a part, call `revision_recheck` on the new revision with `previous_review` set to the immediate parent's signed review. This reuses the old tool coordinates against the new part STEP. Inspect `recheck.evidence.manufacturing` and `machining_review.handle`. Correct stale coordinates with a fresh review plan. A packet using that review as both drawing and BOM automatically requires the attached simulation. Standalone reports can be required by part ID through `required_machining` and supplied as a `machining` map. Missing evidence, wrong stock, failed cuts and mismatched revisions cannot qualify.

Indexed operations support rectangular stock, rigid orthogonal reorientation and explicit three-axis paths. The check does not model the flip trajectory, clamp forces, machine dynamics or turning. A passing simulation still needs independent process and shop review.

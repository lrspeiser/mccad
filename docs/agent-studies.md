# Compare designs with McCAD

This guide covers development build 0.19.14. Run it from this branch or the separate Mac preview. The public 0.19.7 download predates these tools.

## Recorded studies

| Study | Plans screened | Built assemblies | Passed | Rejected after build | Nondominated passing candidates |
|---|---:|---:|---:|---:|---:|
| [Display stand](../examples/stand-study-972.zip) | 10,944 | 972 | 972 | 0 | 10 |
| [Two sensor plates](../examples/fixture-study-640.zip) | 640 | 640 | 322 | 318 | 6 |
| [Sensor tray](../examples/engineering-review.zip) | 300 | 300 | 264 | 36 | 5 |

[Watch the display stand assemble](../examples/milestones/53-stand-study.mp4) · [Watch a failed fit and its correction](../examples/milestones/54-fixture-study.mp4)

The videos use tessellated exported STEP geometry. The exploded view and movement between sampled placements are animations. Collision and clearance numbers come from the CAD runs. These studies contain no physical measurements.

**Display stand.** A [fixed brief](../examples/stand/studio.json) defines the monitor, laptop and load assumptions. Screening eliminated 9,972 candidates. The rest included 324 shapes, each in three woods. An audit reopened the 972 STEP assemblies and counted 2,916 valid solids. The selected walnut bridge measures 660 × 200 × 170 mm. The simplified centered beam model predicts 0.463 mm sag and 15.637 mm remaining clearance including a 5 mm allowance. Support retention, tipping, material variability and the actual devices still need review. The verified tradeoff set uses lift, modeled mass and predicted sag.

**Sensor plates.** Two user-supplied feature graphs have two or three holes per plate. Eight widths × four depths × ten offsets × two architectures produced 640 builds. The reviewer requires at least 4 mm between plates and no more than 80 g total. With width 48 mm, depth 36 mm and rear origin X = 44 mm the plates overlap by 1,152 mm³. At X = 54 mm the gap is 6 mm. The three-hole pair weighs 70.035 g using the assigned 6061-T6 reference. The two-hole alternative weighs 72.207 g. A separate check compared all 640 CAD gaps with the analytic spacing. The archive preserves every STEP, including rejected geometry. This example checks fit and modeled mass only. It leaves fasteners, loading and electrical details open.

[The tray search](engineering-cycle.md) used two profiles with linked and mirrored dimensions. Each trial measured the actual web and floor against a 2 mm minimum. A 3 mm preference was a separate objective. Ranking ignores sub-microgram numerical differences in mass. The recorded job took 29.9 seconds. Earlier examples retain their original versions and recorded rankings.

Five local workers completed each study. The recorded stand job took 86.2 seconds with Metal for Pareto comparisons. The fixture job took 40.2 seconds with CPU ranking. Timings exclude retrieval of all result pages, the separate audit and preview rebuilds. Hardware, concurrent jobs and model complexity affect these numbers.

## Try it in chat

> Compare two layouts for two 6061-T6 sensor plates, each 8 mm thick. Try two holes and three holes. Vary width from 42 to 56 mm by 2 mm, depth from 30 to 39 mm by 3 mm and rear X from 44 to 62 mm by 2 mm. Target 48 × 36 mm and rear X 54 mm. Require a 4 mm minimum gap and 80 g maximum combined mass. Run all 640 CAD checks, show one rejection and present the two lightest options at the target dimensions. Leave them as previews.

The agent supplies the geometry for an open-ended chat prompt. To reproduce the exact experiment, use [the complete fixture definition](../examples/fixture-study.json). It includes hole positions and material data. From the repository root with the local engine built, run the following in fresh output directories.

```sh
uv run python -m examples.native_grid /tmp/mccad-sensor
uv run python -m examples.full_search /tmp/mccad-stand cpu
```

Pass the Mac executable path as a second argument to `examples.native_grid` to run that build's MCP server. On Apple silicon with MLX available, replace `cpu` with `metal` in the second command. The GPU compares Pareto ranks. CPU processes build and check the solids.

## Agent workflow

1. Call `workspace_capabilities` and inspect the actual tools and budgets. A headless workspace has 142 direct tools. The Mac server adds eight viewer tools. Team connections use a role-specific tool list. A count records discoverability, not successful use of every tool on every model.
2. Call `study_define` with `{"request": <contents of fixture-study.json>}`. This signs the input. `study_submit` takes `{"request":{"definition":"<signed definition handle>"}}`. Keep the returned job ID.
3. Poll `job_status` with `{"request":{"job":"<job ID>"}}`. Read progress with `job_events`. Use `job_cancel` to stop the job explicitly. Disconnecting or stopping the chat turn can leave a study running. `job_retry` reuses saved passing and failing trials and needs a remaining trial budget.
4. Call `study_results` with `{"request":{"handle":"<result handle>","view":"verified_frontier","limit":6}}`. This view filters passing trials to the tradeoff curve. A candidate is on that curve if no other checked candidate is at least as good on every objective and better on one. Use `verified` to see all passing options, `rejected` to inspect losses and `all` to include unevaluated plans. Follow `next_offset`. The `pareto` view concerns screening estimates.
5. Open a completed candidate with `desktop_present` using `row.exact.handle`. Download files via `artifact_manifest` and `artifact_read`. Use `study_materialize` with the **study result handle** and `candidate` ID to rebuild a passing design as an editable preview. Review it before using `change_commit`. Preserve the same base revision.
6. Use `agent_session_start` for the same scoped actions as CAD Chat. Supply a project, branch, brief and the accepted base if any. Pass an optional signed `viewed` preview to carry forward its source. The response includes a signed session and the 84 scoped action names. Many overlap direct workspace tools. This local session does not call a language model. It checks the project head on each call.
7. Use `agent_session_tool` with `{"request":{"session":"<session>","tool":"set_brief_checks"}}` to inspect the input schema. Add `arguments` to execute the action. The example below freezes independent mass and gap criteria. Use the session's `study_materialize` with `arguments.request` and `arguments.label` to stage a checked option. Inspect `ready`, `brief_checks` and `handle`. A session cannot approve the option. The API takes the same inner request bodies at `POST /v2/agent/start` and `POST /v2/agent/tool`.

```json
{
  "request": {
    "session": "<session>",
    "tool": "set_brief_checks",
    "arguments": {
      "contract": {
        "checks": [
          {"kind":"mass","label":"Pair mass","minimum":0,"maximum":80},
          {"kind":"occurrence_gap","label":"Plate gap","first":"front","second":"rear","minimum":4,"maximum":100}
        ]
      }
    }
  }
}
```

### Review the results on a Mac

In **Project contents → Options**, open the CAD trials list. Select the study, filter passing or rejected candidates, and search by shape or candidate ID. Sort by modeled mass and page through six at a time. Click a row to open its CAD. Incoming trials leave the selected view in place. Use the `study_results` tool for the authoritative ranking and the signed evidence.

For a new project, call `agent_session_handoff` with `{"request":{"session":"<session>","title":"Sensor study","options":["<first preview ID>","<second preview ID>"]}}`. HTTP uses `POST /v2/agent/handoff` with the inner object. The session and Mac app must use the same local workspace. The ordered list contains one to six IDs returned by scoped previews. The app offers those alternatives in a new project. The command never overwrites an existing project conversation or commits a design. For a project that already has a conversation, use `desktop_present` to display the signed result.

## Define your own study

Use `native_grid.v1` with one to twenty named `custom.v1` templates in mm and up to twelve axes. A template contains a complete editable graph. Each axis supplies an existing sketch dimension, formed feature dimension or free occurrence X/Y/Z placement, plus a list of values, target and positive scale in mm. Placement is relative to the parent frame. Shared project parameters update bound dimensions together. Each shared parameter needs only one axis. Active configuration overrides remain separate from the default.

The screen score is the sum of absolute deviations from targets divided by their scales. Exact checks add measured model mass, interference, warnings and the declared gap constraints. Set `rank_by` to `mass_g` to rank passing builds by mass first. Supply material records for every part of every template when using a mass checklist. A density alone can supply an estimate, while the checklist requires explicit material assignments. Preserve vendor checks by using the fitted swerve family for a fitted base.

Promoted native studies retain mass, gap, opening and cutter requirements. A stored branch wiring plan also runs in every exact native trial. [Inspect the 300-position experiment](validation-cycle.md) and its CAD readback.

Screen at most 16,384 candidates. Build up to 1,024 with one to six concurrent workers. Defaults remain 4,096 screened, three exact checks and two workers. A grid beyond the screen budget is truncated in enumeration order. Templates alternate for each tuple. Use `coverage` for broad sampling of normalized dimensions or objective scores across architectures. For stands it keeps the first-ranked wood per geometry. Use `diverse` for one representative per architecture followed by ranked alternatives. Use seeded `uniform` for a random baseline. A result is conditional on the specified templates, bounds and checks. This process cannot establish a global optimum.

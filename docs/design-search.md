# Design search with exact CAD finalists

McCAD can rank hundreds of variations of a mechanical brief, build and check the strongest candidates in parallel, and expose the geometry and measurements for review. The current search uses registered engineering generators, including supports, equipment plates, enclosures, risers and drive assemblies. Each generator defines its parameter domain and provides its own exact checks.

[Watch the 27-second assembly review](../examples/milestones/35-design-search.mp4) · [Download verified STEP and evidence](../examples/support-design-search.zip)

## Start a study

Send `study_define` a project, branch, expected base revision, engineering brief and budgets. Set `base` to the head revision when working on an existing branch. The study screens with the generator’s objective set. Optional ordered `objectives` choose the ranking fields and the dimensions for Pareto comparison. McCAD minimizes them in the supplied order when it ranks candidates. Feasibility remains governed by the brief's hard limits.

```json
{
  "project": "support-demo",
  "requirement": {
    "kind": "support_load.v1",
    "span_mm": 140,
    "end_load_n": 10.16,
    "acceleration_g": 8,
    "max_tip_mm": 0.075,
    "max_mass_g": 60
  },
  "screen_budget": 512,
  "trial_budget": 3,
  "parallel_trials": 3,
  "time_budget_s": 300,
  "strategy": "ranked",
  "seed": 13
}
```

1. Call `study_submit` with `{"definition": "<study_define handle>"}`. Repeating the same submission returns the same job.
2. Read `job_status` with `{"job": "<job ID>"}` and `job_events` with the same ID and a cursor. `job_list` shows queued and completed studies in the current workspace. Studies continue after the client disconnects.
3. Pass the completed result handle into `study_results`. Use `view: "all"`, `"pareto"`, `"verified"` or `"rejected"`. Screen estimates and exact measurements have separate fields. Pass an exact candidate’s `exact.handle` to `desktop_present` or `artifact_read`. In the Mac app, select the candidate to see the solid and exact checks.
4. Send `study_materialize` the result handle and passing candidate ID. It returns a normal change preview. Pass the reviewed preview to `change_commit` to add the editable revision. A stale base requires a new study or a separate review from the current revision.

`job_cancel` signals the current job, including child workers. Completed checkpoints and their artifacts remain available in job events and artifact storage. `job_retry` accepts a failed or cancelled job plus an explicit `trial_budget` within that definition’s uncompleted exact-trial count. Already checkpointed pass and fail results are reused. Two jobs can run at once in a workspace, shared with large assembly edit jobs. Each running study allows up to three concurrent exact trials. Execution time starts when the job gets a worker slot. Calls on the HTTP interface use the corresponding `/v2/studies/*` and `/v2/jobs/*` routes. The legacy assembly job tools continue to address their existing queue entries.

## Benchmark

The development brief evaluated 416 unique support candidates across plate, tee, channel and box sections. Ten passed the estimate-based limits and six were Pareto candidates. The first two mass-ranked options exceeded the 0.075 mm limit when analyzed on the fine STEP-derived mesh. The third passed at 0.06659 mm and weighed 39.69 g. The archive includes their real solids and the editable source for the applied design.

The seeded uniform baseline sampled without replacement from the same eligible designs. Both methods used three exact trials per brief. The two comparison briefs had different span, load and limits. They were fixed before running exact verification for either strategy.

| Brief | Ranked passed | Uniform passed | Lightest ranked pass | Lightest uniform pass |
|---|---:|---:|---:|---:|
| 140 mm development support | 1/3 | 2/3 | 39.69 g | 44.23 g |
| 106 mm comparison support | 3/3 | 3/3 | 14.88 g | 16.74 g |
| 155 mm comparison support | 3/3 | 3/3 | 33.48 g | 33.48 g |

All 18 finalist STEP files reopened as valid solids. The signed Mac build reproduced the same accepted revision, and the portable archive rebuilt it in a separate workspace. In a recovery test, stopping the worker after one checkpoint left two exact trials to run. Retrying reused that checkpoint and selected the same passing support. On the development brief, ranking found the lighter passing design and uniform sampling found more passing choices. The experiment covers one registered generator, two comparison briefs, one seed and local CPU workers. The verified design uses a nominal demo material and an idealized cantilever load case. Physical qualification, sourced material confirmation, broader domain comparisons and GPU and remote worker parity are open.

Run the same MCP comparison in a fresh workspace with the FEA dependencies installed.

```sh
uv sync --extra fea
uv run python -m examples.study_search --output /tmp/mccad-support-study
```

For a packaged Apple silicon app, pass `--app /path/to/McCAD.app/Contents/MacOS/McCAD`. The comparison reconnects after submission to verify that the desktop MCP process can exit while the jobs continue.

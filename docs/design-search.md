# Design search with exact CAD finalists

Outpace can rank hundreds of variations of a mechanical brief, build and check the strongest candidates in parallel, and expose the geometry and measurements for review. The [0.19.15 study guide](agent-studies.md) covers user-defined native grids and the expanded search budget. Built-in engineering generators, including supports, equipment plates, enclosures, risers and drive assemblies, each define a parameter domain and exact checks.

[Watch the 27-second assembly review](../examples/milestones/35-design-search.mp4) · [Download verified STEP and evidence](../examples/support-design-search.zip)

The [Metal and architecture comparison](#cpu-and-metal-comparison) screens 10,944 display-stand designs and builds three different styles. [Watch the 32-second replay](../examples/milestones/50-design-search-metal.mp4) · [Download the editable projects, STEP, DXF and evidence](../examples/display-pareto-study.zip)

## Start a study

Send `study_define` a project, branch, expected base revision, engineering brief and budgets. Set `base` to the head revision when working on an existing branch. The study screens with the generator’s objective set. Optional ordered `objectives` choose the ranking fields and the dimensions for Pareto comparison. Outpace minimizes them in the supplied order when it ranks candidates. Feasibility remains governed by the brief's hard limits.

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
3. Pass the completed result handle into `study_results`. Use `view: "all"`, `"pareto"`, `"verified"`, `"verified_frontier"` or `"rejected"`. Screen estimates and exact measurements have separate fields. Pass an exact candidate’s `exact.handle` to `desktop_present` or `artifact_read`. In the Mac app, select the candidate to see the solid and exact checks.
4. Send `study_materialize` the result handle and passing candidate ID. It returns a normal change preview. Pass the reviewed preview to `change_commit` to add the editable revision. A stale base requires a new study or a separate review from the current revision.

`job_cancel` signals the current job, including child workers. Completed checkpoints and their artifacts remain available in job events and artifact storage. `job_retry` accepts a failed or cancelled job plus an explicit `trial_budget` within that definition’s uncompleted exact-trial count. Already checkpointed pass and fail results are reused. Two jobs can run at once in a workspace, shared with large assembly edit jobs. Each running study allows up to six concurrent exact trials and up to 1,024 builds. Execution time starts when the job gets a worker slot. Calls on the HTTP interface use the corresponding `/v2/studies/*` and `/v2/jobs/*` routes. The legacy assembly job tools continue to address their existing queue entries.


Use `strategy: "diverse"` to verify the best eligible candidate in each generator-defined architecture before filling the remaining trial slots by rank. A display-stand study can then verify bridge, round and panel ends in the same run. Use `"ranked"` for the default lexicographic ordering and `"uniform"` for a seeded comparison. The signed results give both total and feasible counts by architecture.

`workspace_capabilities` reports the installed Pareto backends and the maximum screen budget of 16,384 candidates. Set `pareto_backend: "metal"` to compare the feasible candidates on an Apple GPU. The CPU computes objective values and assigns equal integer ranks to equal values on each axis. The Metal kernel compares these ordinal ranks and preserves strict dominance and ties, including values that differ by less than float32 can represent. The shortlist, geometry builds and exact verification still use the normal CPU path. CPU is the default and Metal requires the optional local MLX runtime. [MLX custom Metal kernels](https://ml-explore.github.io/mlx/build/html/dev/custom_metal_kernels.html)

## CPU and Metal comparison

The display study used the same brief, budgets and candidate generator for CPU and Metal. Both screened all 10,944 options, found the same 972 feasible designs and returned the same ten Pareto candidates. The ordered shortlist and its exact verification results agreed. In each run the bridge, round and panel CAD reopened as three valid STEP solids per assembly.

| Comparison on Apple M5 Max | CPU | Metal |
| --- | ---: | ---: |
| Cold Pareto stage for the display brief | 0.021 s | 0.270 s |
| Complete display study including three exact builds | 7.48 s | 7.72 s |
| Warm Pareto comparison of 8,192 synthetic contenders, median of seven | 1.201 s | 0.0027 s |

The synthetic workload keeps every point on the four-objective frontier and measures only Pareto computation. It excludes CAD builds and objective generation. The real display study includes initialization and exact geometry. The archive preserves measured timings, candidate records and both objective frontiers.

When the laptop height rose by 20 mm, the initial 170 mm stand had a modeled −4.36 mm vertical gap. A new study raised the support to 190 mm and the selected version cleared the higher laptop by 15.64 mm under the declared static load. Both accepted project archives reopened at their recorded revisions in isolated workspaces. The film shows the exact CAD and an illustrative assembly sequence.

```sh
uv run --locked --extra metal python -m examples.pareto_study out/display-pareto --zip out/display-pareto-study.zip
.tools/film/bin/python -m examples.film.pareto_study out/display-pareto out/50-design-search-metal.mp4
```

GPU meshing, remote workers and hardware qualification remain open. The [notarized Mac 0.19.0 pilot](mac-0.19.md) bundles the optional Metal backend. CPU remains the default.

## Support benchmark

The development brief evaluated 416 unique support candidates across plate, tee, channel and box sections. Ten passed the estimate-based limits and six were Pareto candidates. The first two mass-ranked options exceeded the 0.075 mm limit when analyzed on the fine STEP-derived mesh. The third passed at 0.06659 mm and weighed 39.69 g. The archive includes their real solids and the editable source for the applied design.

The seeded uniform baseline sampled without replacement from the same eligible designs. Both methods used three exact trials per brief. The two comparison briefs had different span, load and limits. They were fixed before running exact verification for either strategy.

| Brief | Ranked passed | Uniform passed | Lightest ranked pass | Lightest uniform pass |
|---|---:|---:|---:|---:|
| 140 mm development support | 1/3 | 2/3 | 39.69 g | 44.23 g |
| 106 mm comparison support | 3/3 | 3/3 | 14.88 g | 16.74 g |
| 155 mm comparison support | 3/3 | 3/3 | 33.48 g | 33.48 g |

All 18 finalist STEP files reopened as valid solids. The signed Mac build reproduced the same accepted revision, and the portable archive rebuilt it in a separate workspace. In a recovery test, stopping the worker after one checkpoint left two exact trials to run. Retrying reused that checkpoint and selected the same passing support. On the development brief, ranking found the lighter passing design and uniform sampling found more passing choices. The experiment covers one registered generator, two comparison briefs, one seed and local CPU workers. The verified design uses a nominal demo material and an idealized cantilever load case. Physical qualification, sourced material confirmation and further generator comparisons remain open.

Run the same MCP comparison in a fresh workspace with the FEA dependencies installed.

```sh
uv sync --extra fea
uv run python -m examples.study_search --output /tmp/mccad-support-study
```

For a packaged Apple silicon app, pass `--app /path/to/Outpace.app/Contents/MacOS/McCAD`. The comparison reconnects after submission to verify that the desktop MCP process can exit while the jobs continue.

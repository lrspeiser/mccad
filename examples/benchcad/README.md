# Paired drawing trials on macOS

This optional example compares the same signed-in GPT-6.3 Astra model at extra-high reasoning with and without Outpace's CAD feedback. It runs locally using the first five numbered T1 cases and first five T2 cases in the [BenchCAD Public evaluation set](https://huggingface.co/datasets/BenchCAD/benchcad-2.0-public). It never submits results. The data and comparison reports must stay out of the source tree.

## Run

Use a Mac with Git, uv, npm, a signed-in Codex CLI and a Hugging Face login that has accepted the Public evaluation terms. Keep the local results private and retain each canary. Never train on these files or upload the inputs, references, renders or reports. The model receives the questions and tool feedback under your account. Confirm the account is appropriate for evaluation data.

From the Outpace repository root, run the following commands. The run step uses your ChatGPT plan for 20 model turns. The other steps do not call a model.

```sh
trial="$PWD/examples/benchcad/compare.sh"
mkdir -m 700 "$HOME/outpace-drawing-trials"
cd "$HOME/outpace-drawing-trials"
bash "$trial" prepare
PAIRS=3 bash "$trial" run
bash "$trial" grade
bash "$trial" audit
bash "$trial" report
open Comparison.html
```

Use `bash "$trial" status` in the results directory to inspect progress. Run skips existing attempt directories. A failed provider turn needs investigation and must stay separate from scored zeros. Use a new folder for a new experiment. The report expects the runs folder next to it for the STEP links. The viewer requires WebGL 2 and a browser with DecompressionStream.

## What is tested

The test user calls the example's `cad_chat` endpoint over stdio MCP. That endpoint invokes Outpace Studio's subscription launcher for both arms. It starts a fresh, ephemeral Codex process with only a case-specific MCP server, no shell or web search, the same initial PNGs and a shared plain-language brief. The initial turn uses 900 seconds and up to 24 CAD calls per arm, with no separate token limit. Calls and time are checked in the runner. Automatic Outpace feedback is part of the build call. The benchmark's rasterization, Python utilities and submit contract are shared. Stock receives CadQuery and the supplied utilities. Outpace also returns projected STEP views, dimensions, validity, through-bore checks or BOM counts and solid interference volumes, and offers component inspection. The model chooses whether to use the feedback. Outpace never receives an answer key or a grade while designing.

This adapter is an experiment under examples. It does not add arbitrary Python execution to the desktop or network MCP server. The model's Python runs under a macOS sandbox profile with a dedicated environment and a writable per-arm work folder. Use a private folder and trusted input sources. The evaluator and local reviewer parse CAD outside that worker. Do not expose this example as a service or use it for untrusted tenants.

The last successfully exported revision is frozen independently of later scratch files. The pinned [v2.1 scripts](https://github.com/BenchCAD-org/benchcad-2-main/tree/v2.1) score the part STEP or the supplied components and placement matrices. The assembly path uses the same reconstructed reference and candidate as the full verifier and calls its asm_v1 function directly, skipping unrelated diagnostics. Each grade stores the reference hash. The local reviewer adds unscaled spans, volume, aligned centers, positive-volume intersections and a linked 3D viewer. Center matching uses minimum distance within each part type. A symmetric rotation can preserve the same solid. Sampled distances to the matching STEP shells provide a secondary check on rotated parts.

Use this for a private workflow comparison. This is a one-pass subset with a custom budget, local CadQuery 2.8 and MCP adapters. It differs from Core, Kaggle and the standard hosted benchmark harness. See the report for the [API pricing](https://developers.openai.com/api/docs/pricing) assumptions. Token-based dollars estimate standard pay-as-you-go inference. Subscription charges are separate.

## Review and previews

After grading, the optional audit checks the ten pairs against the staged file hashes, requested images and model flags, matching user input, logged servers, limits, token usage and reimported solids. It writes a local audit.json with SHA-256 hashes for the outputs and grades. It expects all 20 turns to have finished successfully. The count of failed MCP calls includes transport and tool errors. A Python error returned as text by a successful tool call is recorded separately in the event log.

The optional previews step opens the local report with Playwright, exercises linked views and the overlays, saves Parts.png and Assemblies.png, and embeds static previews for browsers without WebGL. It requires all 30 meshes, including the references. You can point CHROMIUM to your own local browser executable.

```sh
npm install --prefix view_lib --no-fund --no-audit playwright
view_lib/node_modules/.bin/playwright install chromium
bash "$trial" previews
```

Case names and observations are local review annotations. To add them, write notes.json in the private results directory. Use P01 to P05 and A01 to A05 as keys, with optional name, stock, outpace and find strings for each case. Rebuild the report and previews after edits. Keep this file separate from the source and the staged inputs.

A part can also have a section object in its notes. Supply a title, subtitle, window [width, height] and the reference, stock and outpace frames. Each frame has three vectors in the STEP file's native coordinate system. Use start for the top center of the window, right for its horizontal direction, and down for the perpendicular direction of the depth measurement. The reviewer cuts the STEP at this plane and computes solid intervals along the centerline. Use corresponding frames on all three models. To check a single ray from the results directory, run the following with a local STEP and coordinates in millimeters.

```sh
tools/.venv/bin/python "$(dirname "$trial")/section.py" model.step \
  --origin 0 0 0 --direction 0 0 1 --length 100
```

## Goal Based Design trials

The Outpace side receives a generic ranked drawing brief in goals.json. It prioritizes dimensioned features, functional paths and supplied components. Every successful save includes a review of the exported geometry. Part reviews sample wall sections and flag open or thin connections to larger bores. Assembly reviews compare the supplied BOM and measure overlaps. The model can spend a call on `compare_drawing` to overlay a view on a drawing crop. The interactive report links to marked views, measurement files, overlays and the model’s revision notes. These notes are separate from independent grading.

For an optional unscored design change after the trial, use [Review bore openings](../../docs/goal-based-design.md) on the saved candidate. Keep that directory outside runs. To include a fourth section in the report, place the exported alternative at alternative/option.step and add the alternative frame to the private section object. The extra section does not enter the score, timing, budget or cost. Keep the original final answer unchanged.

To overlap scoring with a batch, create an empty private judge directory alongside runs with a public symlink to the evaluator dataset. From judge, run the following with the same environment as the regular grader. This optional command waits for all ten pairs. It hashes both final submissions before scoring each pair and checks them again before geometry measurement.

```sh
PYTHONPATH="$repo:$PWD/../tools" ../tools/.venv/bin/python "$repo/examples/benchcad/grade_pairs.py" ../runs
```

Set `repo` to the absolute path of your Outpace source tree. Use either the regular grade command or the overlapping grader for a batch.

## Three assembly holdouts

For a separate Outpace-only evaluation, start in the repository root and use a fresh private folder. Each group makes three model calls through the example MCP chat endpoint, with one complete turn per case and the same budget as above.

```sh
trial="$PWD/examples/benchcad/compare.sh"
mkdir -m 700 "$HOME/outpace-build-holdout"
cd "$HOME/outpace-build-holdout"
bash "$trial" prepare-build
bash "$trial" build run
bash "$trial" build grade
bash "$trial" build report
open Holdout.html
```

The **build** group uses the first three numbered T5 assemblies. The model sees the drawing set, BOM and supplied components. It must model the missing types and position all the parts. The grade multiplies the mean part score for those modeled types by the assembly score. The **placement** group uses T2 cases 006 through 008 with all components supplied. Use a different folder and replace `build` with `placement` in the four commands to measure that task separately. Both call the pinned headline functions directly and skip the legacy metrics.

Run grade after the MCP turns close. Grading records hashes of the final exports, checks the reference hash, and refuses changes to frozen answers. Report verifies input hashes and drawing arguments. It expects an exported model from each turn. Keep the generated HTML in place for its local drawing and STEP links. Select an assembly, drag to rotate, then choose a part or show the reference outline. Center offsets use nearest matches within each part type after rigid alignment. A missing match is excluded from the maximum. The supplied CAD can itself contain intersecting solids.

These public cases are held out of this workflow's inputs and tuning. Vendor pretraining exposure is unknown. A score measures geometric reconstruction. It cannot establish mechanical performance or ability to invent a design from an open brief. Keep the canary, all files and all derived artifacts local and private.

## Compare all three providers on five assemblies

Use a fresh private directory for this experiment. The same evaluation terms above apply. Sign in to Codex, Claude Code and Antigravity CLI with access to the models listed under [Best](../../docs/connect-agent.md#choose-the-effort-for-a-design). The run uses 15 model turns from your accounts. The local CAD tools receive only the supplied components, drawing, bill of materials and project context. The grader alone receives the references.

```sh
trial="$PWD/examples/benchcad/compare.sh"
mkdir -m 700 "$HOME/outpace-quality"
cd "$HOME/outpace-quality"
bash "$trial" prepare
npm install --prefix view_lib --ignore-scripts --no-fund --no-audit playwright
view_lib/node_modules/.bin/playwright install chromium
TRIALS=3 bash "$trial" quality run
bash "$trial" quality grade
bash "$trial" quality report
open Assemblies.html
```

Each invocation of the isolated Outpace MCP chat gets 900 seconds and up to 24 calls, plus the drawing attachment. This tests model placement using the shared quality policy and the private evaluation tools. The desktop UI is outside the timer. The final saved submission counts even when a turn reaches its deadline. A timeout without one scores zero. Review service errors separately. Avoid reusing a lab for new comparisons. A retry of the run command skips existing folders.

Select a row to rotate the aligned results, overlay the reference or isolate one part. The 0.1 mm highlight is a diagnostic on sampled surfaces. It is independent of the official assembly metric. The report links to local STEP files and includes a CSV with seconds and estimated API equivalents. Keep the canary, report and source folders together. Review the dated pricing assumptions before interpreting costs. A partial price covers only completed steps with counters. A missing price is unknown.

## Blind correction pass

Use the completed quality lab above as the original. The same restrictions on private evaluation and provider use apply. Run from the repository root. The correction pass consumes up to 15 additional subscription turns. The timed attempts are separate from the earlier build budget.

```sh
trial="$PWD/examples/benchcad/compare.sh"
prior="$HOME/outpace-quality"
mkdir -m 700 "$HOME/outpace-corrections"
cd "$HOME/outpace-corrections"
bash "$trial" verify seed "$prior"
TRIALS=3 bash "$trial" verify run
bash "$trial" verify grade "$prior"
bash "$trial" verify report
open Review.html
```

Each provider starts with only its own prior instance transforms, the drawing, parts list and original unplaced parts. No prior answers from chat, source code, grades, comparisons or references are copied to its workspace. If there was no saved submission the trial starts fresh. An untouched original remains the final candidate unless a successful save supersedes it. Every save reruns the geometric checks. Inspect the last verification receipt to confirm the screen finished before the deadline.

The grader starts after all fifteen turns are sealed. It rechecks original input hashes and grades the final answers at fixed scale. The before/after report shows the additional review time, cost and whether geometry differences above 0.1 mm remain. Scores on these known cases do not establish an effect independent of extra time or generalization to unseen designs. Keep both lab directories in place for local links. Do not distribute reports, drawings or meshes.

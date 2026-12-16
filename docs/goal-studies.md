# From a throughput goal to a layout decision

In the Mac development build, open **Design → New Design** and enter a goal in CAD Chat.

> Design an FRC robot that can process the most balls per second possible.

Use **Compare layouts & decisions** in the Flow study card. The proposal is fixed after the search. The retest can disagree. Scroll past the layouts to inspect assumptions, rejected limits and the modeled benefit of changing one capacity at a time. **View layout** shows the placement checkpoint. **Watch replay** renders a local MP4 of the comparison, the inventory during the first retest and the sensitivity calculations. Video requires the tracking dependencies, ffmpeg and ffprobe.

Try a follow-up in the same project.

> Use full match cycles. Collect for 6 seconds, travel for 2 seconds and unload in 3 seconds. Keep the same hardware choices and rerun the comparison.

Select earlier runs in the comparison window. Revisions retain the prior run, changed fields, reason and prior finalist. The stored study and the CAD checkpoint are scoped to the project, branch and accepted revision. Changing a requirement in ordinary prose does not change a saved study until chat calls the reconsideration tool. Check the new run and mission fields. A study doesn't apply, purchase or release any parts.

A second example works without FRC terminology.

> Design a packing line that can process as many small tea cartons per second as possible. Keep the machine under 2.5 metres long and under 1500 W. Assume a steady supply and compare layouts.

## Who made each decision?

The Mac app uses its configured chat provider to interpret the goal, choose module families and propose unconfirmed parameters. Natural language needs a signed-in provider. A fresh prompt can produce a different hypothesis. This step happens inside Outpace's provider path. A separate assistant is unnecessary.

The local solver generates combinations, applies explicit bounds, simulates queues, ranks candidates, retests the shortlist and diagnoses rate limits. The provider cannot insert measured performance into a solver result. **Rates, prices, size, stop rates, yield and other model inputs are estimates unless independently sourced.** Check the signed settings, including defaults, before relying on a result. The same settings, engine and seed can be replayed directly through MCP without a model.

## Model and limits

Each station family can run in one or more parallel lanes sharing the same buffers. Rates add across operating lanes. Resources multiply per lane. Storage is a single finite buffer. The output queue has a separate staging limit. A straight layout adds station lengths and interface gaps, uses the widest bank of lanes and takes the tallest module. For spheres, a basic span and volume check rejects impossible buffer claims. Actual packing, guides and clearance need independent verification.

- **Continuous** starts empty. Inlet, transfer and exit run concurrently.
- **Cycle** starts empty. It collects, travels without processing, then transports and unloads. The denominator includes the entire cycle. Remaining items are counted as residual inventory. The next independent trial starts empty.
- **Burst** starts with the requested stock and disables the inlet. A buffer too small for the preload is ineligible. The inlet still occupies space and consumes the declared resource budget.
- **Score** is departed items times the specified expected yield divided by elapsed seconds. Yield is an expectation. The replay shows raw item counts. Choose mean or empirical lower decile. Ties use mean, lower decile, lower cost, lower mass and a stable per-study ID. A target is reported separately.
- **Variability** uses one uniform speed derating per stage and trial plus independent stochastic lane outages and deterministic recovery rounded up to simulation ticks. The queue model uses a 62.5 ms tick, with at least one tick per handoff. A half-step check on finalists flags a mean difference above both 5% and 0.01 items/s. Outage samples change with the grid. Convergence remains unproven.
- **Search** screens at most 12,000 combinations. A default compute budget limits simulation to at most 768 candidates, prioritizing optimistic bounds and different module families. Set simulation_limit for a larger pass, subject to a 25-million-step budget across candidate trials. Compare the simulated counts and IDs in rows.json before claiming two comparisons used the same pool.
- **Evidence** uses paired scenarios within each partition. Search, retest and diagnosis use separate seed streams. Repeated studies using the same seeds reuse those scenarios. The finalists are diverse representatives, so search rank across all candidates and the order of listed finalists can differ. Inspect rows.json for every scored candidate. A new seed or external benchmark is required for independent validation after tuning.
- **Diagnosis** compares isolated capacity increases and elimination of stops. Resource constraints are relaxed for these probes. A positive result motivates a design change and another constrained evaluation. It cannot establish a physical cause.

The CAD output is a review-only arrangement of rectangular module envelopes. STEP readback, spans and static envelope overlap checks are real. Its equivalent densities approximate the input budget within the CAD kernel's supported range. Use the input mass budget. Detailed mechanical design, contact physics, correlated jams, electronics, drive loads, game-rule compliance, scoring, reliability and manufacturing remain separate engineering work.

## MCP and HTTP

Use the local stdio server or authenticated POST. The HTTP path is `/v2/goals/` plus the MCP name with underscores changed to hyphens. The HTTP body is the contents of the MCP `request` field. See [OpenAPI](openapi.json). Provide the [example study](../examples/parcel-goal.json) as the request for `design_optimize`.

| Tools | Purpose |
| --- | --- |
| `goal_define`, `goal_decompose`, `system_model` | Pin a project and its explicit study, inspect functions and verification needs, and retrieve exact editable settings. |
| `architecture_generate`, `architecture_combine` | Page every combination and cross stage choices within one study. |
| `experiment_plan`, `design_optimize` | Inspect the trial design or execute the entire search directly from a project and study. |
| `flow_analyze`, `bottleneck_find`, `sensitivity_analyze` | Replay a selected candidate, test changes and sweep delivery windows. |
| `decision_explain`, `decision_reconsider` | Retrieve a decision or revise selected inputs in a new signed result. |
| `goal_layout`, `goal_video` | Produce the placement checkpoint or retest film and access signed files with `artifact_read`. |

Example follow-up using the handle returned by `design_optimize` in the same workspace.

```json
{
  "handle": "<signed result>",
  "reason": "Compare all eligible layouts on a three-second delivery window",
  "replace": {
    "mission": {"mode": "cycle", "collect_s": 6, "travel_s": 2, "deliver_s": 3},
    "simulation_limit": 768
  }
}
```

Reconsideration patches only supplied mission and limit fields. A null limit removes a cap. A supplied list replaces all options for that stage. IDs encode option indices and lane counts. When family lists change, compare physical inputs as IDs can refer to different hardware.

## Repeatable checks

Run `python -m pytest -q tests/test_goals.py` after building the release Rust compiler. For a live test, run `bash desktop/verify-flow-chat.sh /path/to/Outpace.app /path/to/new-output` on a signed-in Mac with a build matching this checkout. The test sends the two prompts above through the app's configured Codex provider, uses a disposable app copy and workspace, and checks native chat state, layouts, project isolation and history. It uses your provider subscription. It cannot certify physical performance.

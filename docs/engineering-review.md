# Reviewing a design change

This guide covers the 0.19.11 development build. Start with [CAD Chat](mac-app.md) or use the same saved CAD results through [MCP](mcp-hooks.md) or [HTTP](openapi.json). The Mac app can display the results while an outside agent runs a study.

## Keep working during a build

Send a change, then type a follow-up and press Return while Outpace is working.

> Keep the battery flat. Show me how the bracket positions changed and flag any clashes.

> Use that result to review the wiring plan. Leave the geometry alone.

- **Queue** saves text for this project and branch, including the selected provider and model. Queued messages run in order against the latest design available when each turn starts. Name important parts explicitly. A transient selection does not carry forward. Wait for the active turn to finish before attaching a new reference.
- Expand the queue to edit or remove an unsent message. Editing moves it back to an empty composer. **Pause queue** lets the active turn finish. **Stop** interrupts that turn and pauses the remaining messages. It does not undo work already saved.
- Check the design and choose **Resume** after stopping, an error, a choice between multiple previews, switching back to a project or reopening the app. Pending messages stay local until dispatched. Sending via Codex shares the relevant context with OpenAI.

## Check what changed

Choose **Compare before and after** on the viewed option or under **Project → Checks**. When Outpace can identify the previously viewed preview on the same base, it uses that model. Otherwise it looks for the base revision. A first model without an earlier result has no comparison. Look at the changed occurrences, measured values and source files behind each calculation. A changed assembly can reopen checks that passed on the previous one.

Open **History** to inspect a rejected exact trial. Open **Checks → Inspect conflicts** to locate the colliding parts. A completed failed trial has its own signed, view-only checkpoint. An interrupted build or a failure before geometry exists may have only a trace. Applying an option and approving hardware for fabrication remain separate decisions.

For a fitted X2i, the side view dimensions come from the motor housings, pan underside and nominal tire plane. Horizontal positions are schematic. Choose **Highlight motor housings** to find all eight in the assembly. Steering clearance and floor clearance refer to different surfaces. [Read the fitted example](x2i-workspace-qualification.md#reviewing-subsequent-changes)

You can give the agent a quantitative requirement with a unit and limit.

> Require calculated rail sag at or below 0.45 mm. Show me the result and which file supports it.

A brief check for that request can use `{"kind":"engineering","metric":"sag_mm","operator":"<=","limit":0.45,"label":"Rail sag (mm)"}`. The engine reads the value from this result's loads report. Missing evidence stays unverified. Supported metrics include rail bending, shank shear, wall bearing, mass, motor height above the floor, module clashes and sweep clearance. [Metric definitions](../mccad/engineering.py)

## Plan wiring and estimate voltage drop

Open **Project → Electrical** on a model with a wiring plan. Choose **Show wires**, select a link to isolate it, or choose **Hide wires**. Review endpoints, allowances, channels and proposed CAN addresses. Generated links may share an anchor. The colored lines show intended paths in assembly coordinates. They have no cable volume and do not establish clearance, connector access or bend radius. Use [harness planning](harness-routing.md) for a more detailed route study.

Try this hypothetical case on a copy. It illustrates a failing requirement.

> On a 12 V source, assume 20 milliohms shared resistance and a 14 A supply limit. The drive takes 10 A with a 30 milliohm loop and requires 11.5 V. Logic takes 2 A with a 10 milliohm loop and requires 10 V. Check both devices and show why any limit fails.

At 12 A total the shared drop is 0.24 V. The 11.76 V bus leaves the drive at **11.46 V**, 0.04 V below its stated minimum. Logic sees 11.74 V. The resistive loss totals 5.92 W. These constant-current estimates cover the entered devices only. Inrush, transients, heating, protection, connector ratings and physical verification remain open. The values here are example inputs.

## Call the engine

For MCP, pass the JSON body under the tool's `request` argument. For HTTP, send the body directly with the local bearer token.

| Task | MCP | HTTP POST |
| --- | --- | --- |
| Calculate DC load voltages and losses without a CAD model | `circuit_power_budget` | `/v2/electrical/power` |
| Review saved geometry, changed parts and evidence, or try an engineering scenario | `engineering_review` | `/v2/engineering/review` |

Power request for the example above

```json
{
  "source_v": 12,
  "common_mohm": 20,
  "current_limit_a": 14,
  "loads": [
    {"device": "drive", "current_a": 10, "loop_mohm": 30, "min_v": 11.5},
    {"device": "logic", "current_a": 2, "loop_mohm": 10, "min_v": 10}
  ]
}
```

Each branch loop resistance includes supply, return and contacts, excluding the shared path. To associate this calculation with a model, place the power body under `scenario.power`. Match device labels to the wiring plan.

Start a review with `{"handle":"<signed CAD handle>"}`. Use the handle returned by the engine, including its signature. An optional `baseline` selects a distinct signed model in that project and branch. Set `compare_in_viewer` to true for the side-by-side view, or set `show_wiring` to true or false to control the overlay on the open result. Use separate requests for these views.

Example of a proposed extra cable in assembly millimeters

```json
{
  "handle": "<signed CAD handle>",
  "scenario": {
    "cables": [{
      "net": "power", "source": "hub", "sink": "logic", "cable": "example pair",
      "points_mm": [[0, 0, 0], [0, 3, 4], [12, 3, 4]], "slack_mm": 3
    }]
  }
}
```

This path measures 17 mm plus 3 mm of slack. User paths supplement generated links. On a model with measured wheel and motor references, a terrain case can also include `"terrain":{"tire_deflection_mm":5,"flex_mm":2,"obstacle_mm":39,"crest_break_deg":20}` inside the scenario. The calculation subtracts the supplied deflections, then checks an obstacle and a symmetric sharp crest separately. It conservatively applies the peak rise at every motor. It does not simulate wheel contact.

Omit `record` to try a scenario. Set `record` to true with the complete scenario to save a signed report. The next read for this exact CAD result returns the latest saved scenario. A new scenario replaces the previous inputs as a set, so include any cable, power or terrain inputs to keep. The response includes a `scenario_handle` for the saved files. This operation leaves the accepted CAD revision unchanged.

## How much faster are the model choices?

In one local comparison, each setting received the same request once in a fresh workspace through ChatGPT via Codex.

> Make an 80 × 45 × 8 mm rectangular aluminum plate with one centered 6 mm through hole. Give me one checked preview, no alternatives.

| Selection | Time for the complete turn | Result |
| --- | ---: | --- |
| Codex default | 26.3 s | Passed |
| Terra · low | 22.0 s | Passed |
| Luna · low | 23.2 s | Passed |
| Sol · low | 23.7 s | Passed |

All four reopened a single solid and passed the dimensions, centered bore and material checks. Outpace assumed 6061-T6 for unspecified aluminum. Earlier attempts exposed inconsistent handling of centered coordinates and material, so these times use the corrected instructions and tool on the same task. This small test does not establish a quality ranking on unfamiliar designs. The default stays unchanged. Model access depends on the signed-in account.

On one X2i turn about 222 of 272 seconds were CAD work. A separate saved-result review took 14.5 seconds with Terra on low. Those jobs did different work. When you only want an explanation, ask the agent to review the saved design without regenerating it.

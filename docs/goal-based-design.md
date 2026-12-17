# Goal Based Design

Choose **File → New Design** or press **⌘N** to open Goal Based Design in Outpace 0.19.42. The workspace uses a dark background with teal controls. An existing project reopens at its current design. **Open chat** skips the new-design form. Imported assemblies still use the separate placement tools. Choose **ChatGPT via Codex** to use the default GPT-6.3 Astra with extra-high reasoning. You can keep a different model selected. Model turns use the connected account.

## 1. Decide what success means

Write down the user, operating conditions and intended outcome. Try “Move loaded totes between two existing conveyors. Keep soft goods in place during each transfer.” Use **Add reference** for a manual, sketch or photo. Choose **Check environment** to send the goals and project references to the selected model. In the chat header, choose **Edit goals** and use **Suggest priorities** to ask for a ranked draft and a question about the biggest uncertainty. Review the suggestions and choose **Use as draft** before saving.

Separate limits that rule out a concept from preferences. Name the test and its units next to each objective. Use the arrows to rank objectives, highest first. All required limits must pass. The ranking guides choices among feasible options.

| Priority | Outcome | How to tell | Required |
| --- | --- | --- | --- |
| 1 | Fit between the uprights | Measure overall width at most 450 mm | Yes |
| 2 | Meet the line speed | Deliver 12 totes per minute over a stated duty cycle | Yes |
| 3 | Reduce moving mass | Compare mass at equal payload and speed | No |

The accepted goals stay with this local design chat. Changing them makes previous options stale. If your user can tolerate a slower recovery cycle, adjust the test before requesting new options.

Use multiple lines for the setting, outcomes, tests and change requests. Long entries stay editable when a field exceeds its limit. Use the two-page copy button on a message, a limit, the full environment, ranked goals, comparisons or individual designs. Copying a chat message preserves the original Markdown and line breaks, including tables.

### Explore a question from chat

You can begin with a plain message in CAD Chat. When Outpace asks a design question with alternatives, **Environment** shows the goal, past replies and the open question before CAD exists. **Options** compares the alternatives and keeps earlier choices below. Use **Edit goals** to change priorities. The comparison icon in chat opens the same Options view as the sidebar.

You can end the early questions at any time. **Show options now** in chat, Environment or Options compares two approaches using the brief so far. You can also type **I'm done** as a separate chat message. The model labels assumptions and leaves unconfirmed details open. A skipped question never counts as a confirmed answer.

Open **Design** to start early. **Yes, start designing** asks the selected model to build a provisional CAD preview. If you selected an option, the model gets that choice. Otherwise it can propose a direction. Check the assumptions and the model before applying. Starting a preview does not clear outstanding checks or approve CAD.

The guide above the chat box follows the latest step. Use it to return to a comparison, inspect a preview or open checks. A fit result describes that specific model and test. You can queue feedback during a turn.


Click a card to preview your answer. **Send choice** submits it in CAD Chat and uses the selected account. You can also type a different answer in chat. A suggestion stays unselected until you choose it. Copy a question or the whole sequence with the copy buttons.

These early illustrations show a principle or interface. They supply no dimensions or proof of fit. For example, a handheld opener can show the wheels at the rim before the rim profile is measured. Other choices can show a principle sketch, a labeled diagram or an icon. A model can illustrate a proposed interaction using boxes, ellipses, lines, arrows and short labels. Outpace draws these locally. A structured environment review or CAD comparison takes precedence when available.

### Review the operating environment

Outpace draws the sequence of use and asks one question before creating alternatives. For example, the height of a passage matters only if the product must go through it. Decide whether that route is required before setting a maximum height.

Open **Environment** in the left sidebar. Inspect where the product will be used, what it touches, the sequence of use and **Limits & sources**. Each limit shows its condition and available evidence, including units, quoted text and page when known. Verify OCR readings. An unknown dimension stays unknown until someone supplies evidence. Use **Recheck environment** inside the warning after changing the brief or attaching a reference. A matching choice stays selected for review.

Click a direction to preview it on the diagram immediately. **Field overview** returns to the surrounding field. The **Saved** badge marks the confirmed direction. Clicking another choice previews it locally and leaves the saved brief and CAD alone.

For a trench route, the diagram can show a low hopper passing under the nominal opening. A detour shows the ramp and potential storage gain. The figures come from two saved study layouts with matching intake, transfer, outlet, ball diameter and opening. The deck height is an estimate. A side view shows just one layer of the load. Check loaded width, bounce, pitch, tolerances and travel time separately. When evidence is missing the diagram stays qualitative.

Pick a direction or type your own. **Generate comparisons** sends the decision immediately using your selected model. It leaves any separate draft in Chat alone. If important inputs are missing, ask for a qualitative comparison and identify the next measurement before generating CAD.

The following short version of the [operating review prompt](../mccad/operating_context.py) also works as a project kickoff.

> Show where, by whom and in what sequence the product is used. Rank constraints by which ones could rule out a whole approach. For each limit, state when it applies and show evidence in the original units. If there is no manual, mark missing measurements unknown and tell me how to obtain the most important one. Keep preferences separate from requirements. Ask me the one question that changes the most design decisions. Give two or three answers with a concrete tradeoff for each. Wait for my direction before proposing geometry.

### Review a single existing STEP from the start page

1. Enter the mission and at least one ranked objective. For example, put bore isolation ahead of mounting depth if keeping a cavity isolated matters most.
2. Click **Choose a STEP file…** and **Inspect STEP**. Select a marker or **Section** to see the actual cut. An opening is a finding to investigate. It may be intentional.
3. Check the relevant openings and choose **Compare options**. Option A preserves through access. Option B previews a flat bottom with a 1 mm center wall. The marked views come from the STEP. The initial wall thickness is a comparison setting.
4. Click **Mark up B**, circle the wall, and describe the change and affected holes. **Send to Astra** uses Codex with GPT-6.3 Astra at extra-high reasoning. The request includes the annotated section, goals, comment, selected IDs and measurements. The model has one MCP tool to stage the requested wall thickness for the selected openings. **Rebuild locally** takes an explicit thickness without a model turn.
5. Check all the affected sections and the resulting blind depth. **Choose A** or **Choose B** opens the decision. Review the tradeoff, confirm the checkbox and approve the design copy. The confirmation refers to that revision and its STEP hash. The app verifies the saved geometry, then **Show approved STEP in Finder** reveals the new file and decision record. The original file stays untouched. **Review files** opens the local history under the Mac workspace's desktop/goal-reviews directory.

This is a separate design decision for the selected STEP, independent of the native feature history. The decision records your assessment. The measurements cover selected geometry only. Remaining sealing, fastening, stress and manufacturing requirements still need evidence. Geometry screening works on one solid and previews support centered perpendicular round openings away from the ends of a larger cylindrical bore. Use the native project tools for other tests.

## 2. Compare options and mark up the work

**Generate comparisons** requests distinct approaches under the same goals. In **Options**, compare how each approach addresses a constraint, what it trades away and how to test it. A concept sketch shows a working principle. A blocking diagram estimates occupied space. Only a linked CAD preview shows modeled geometry.

Choose **Select design** to open **Design**. Review the selected approach, parts, manufacturing steps, failure modes, tests and blockers alongside any matching CAD. Switch through **Compare options**. The choice stays with the current review, and changing the brief invalidates that choice. Selecting a concept alone does not spend a model turn or apply geometry. When the concept has no current CAD, **Generate CAD** requests a preview of the candidate. Use **View CAD** to examine it. A missing check is unverified. An old preview or a required goal without passing evidence blocks normal approval. Check that each measurement actually represents your requirement.

Open **Mark up** and choose a PDF, an image or an attached reference. Use the pen, oval, arrow, box or line. Page changes keep marks on their original page while the sheet is open. Choose **Attach page** for each page you want to keep before changing documents or closing. The saved attachment is a flattened PNG. Type an instruction such as “Move this hole 8 mm toward the nearest edge and preserve the spacing of the other three.” **Send page & preview** attaches the current page and sends the request to chat. The original drawing stays intact. Use **Draw on CAD** for the existing linked sketch workflow.

Inspect the new option and its checks before choosing **Apply this option** in chat. A message, drawing or proposed brief never approves a design by itself.

For a design from scratch, attach requirements with **Attach document or image**. The composer shows their names. **Open CAD as separate file** starts a separate assembly workspace with its own chat.

### Compare layouts

When a flow study has at least two retested layouts, the placement preview opens a side-by-side comparison. Click **View comparison** near the top of CAD Chat to get back to it. The **Options** panel lists the written proposals even before there are detailed CAD alternatives.

Start with **Concept**. The illustrations use the study’s stage sizes and lane counts. The frame, wheels, belts and hardware are illustrative. Confirm the mechanical design in CAD before building. **Check clearance** changes the assumed deck and opening for both options.

Use the ruler in the window toolbar or **Outpace → Settings → Measurements** to switch between **Metric (mm)** and **Imperial (in)**. The preference is saved locally. Distances in the comparison, CAD inspector, drawing controls and assembly previews change together. Standalone comparisons have their own switch. Original documents, chat history, study notes, solver inputs, engineering reports and exported files keep their source units.

Use **Side** to compare height and **Top** to see the number of parallel lanes. The blocks reserve space for proposed modules. They contain no detailed mechanisms. In Side and Top, circles show one layer of a spherical product. Capacity is an input assumption. Delivered counts come from the simulated rate over one modeled interval. They do not predict scoring accuracy.

Use **Change layout** to compare different finalists. Expand **Parts & tradeoffs** to see the underlying proposal. **Blocking diagram** opens a saved space reservation. The dashed plane in Concept and hatched line in Side show the nominal opening when both the opening and deck height are known. Check width, tolerances and movement separately. **Generate CAD** immediately sends the selected layout to the model. You decide whether to apply any resulting preview.

Use the Mac MCP tool `viewer_goal_compare` with `project`, `branch` and the saved study `handle` to retrieve the same comparison as a standalone HTML document. It can include the project's concept notes and assumptions. Keep the file private. The optional `deck_mm` and `opening_mm` values control the clearance diagram. Outpace can prefill an unambiguous deck datum and opening from the study text. Verify both before use. Changing them does not rerun the model.

#### Compare contact paths

In **Options → View comparison**, the initial pair can show a cutaway and **Run physics comparison**. This appears for current, linked proposals with twin belts through a gap and three roller lanes over a barrier. The solver needs a spherical item, an unambiguous front gap in the notes, a deck datum, equal overall widths and identical downstream stages. Other studies keep their own diagrams. The common design prompt asks what differs, how it might fail and how to compare it fairly.

Check the assumed drive speed, mass and barrier height before running. Choose **Packed rows**, **Staggered** or **Three at once**. Play, pause, scrub or **Jump to jam**. Both views use recorded positions from the same trial. The example is the first pair with a detected jam, otherwise the first pair. The numbers below each animation summarize all trials. Time to 12 averages only trials with 12 crossings. Check how many reached 12.

MuJoCo models spheres, guides, a ramp and ideal powered surfaces. Both drives share a speed and friction coefficient. Each paired seed starts with identical incoming positions and velocities. Counts require the full sphere past the line. An open exit removes it immediately. The four-second window includes startup and can end with pieces in transit. This isolates pickup from storage and discharge. Stalls require less than 20% of one diameter of movement on every axis for 0.4 seconds near the intake. A jam additionally requires guide, barrier or drive contact in at least half the samples. Counts report trials with a jam, including temporary jams. A second time step checks sensitivity. Test actual foam, drive torque, tolerances and downstream integration on hardware.

For the active project use `viewer_design_preview` with `comparison: true`. Pass `comparison.contact_request`, when present, to `viewer_path_compare` as its `request`. A pinned `viewer_goal_compare` also returns `contact_request`. The solver checks the brief and concept pair again before returning. It leaves the workflow and CAD unchanged. Use `python desktop/tests/path_compare_mcp.py NEW_DIRECTORY` on the Mac to save both HTML views and trial JSON. Keep them private. Use `--speed` and `--traction` for paired sensitivity tests in separate output folders.

#### Record a replay on macOS

The exported HTML plays offline without recording. To make a half-speed video of all three patterns from your local export, run the following with Swift and FFmpeg installed. Use a new output directory for each export.

    swiftc -parse-as-library desktop/tests/ContactReplay.swift -o NEW_DIRECTORY/record
    NEW_DIRECTORY/record NEW_DIRECTORY
    ffmpeg -framerate 15 -i NEW_DIRECTORY/frames/%04d.png -vf scale=1440:-2 -c:v libx264 -crf 17 -pix_fmt yuv420p -movflags +faststart NEW_DIRECTORY/comparison.mp4


## 3. Test the riskiest assumption

Choose **Test**, select the visible design, add the conditions and press **Run test in chat**. The agent can use the existing supported engineering tools. Results depend on the project, available geometry and solver inputs.

| Test | Supply | Inspect |
| --- | --- | --- |
| Geometry and fit | Current solid, relevant drawing or sections, required gaps | Marked openings, wall sections, intersections, envelope and drawing alignment |
| Tool access | Diameter, start, direction, travel in mm | Positive intersection volume along the cylindrical approach |
| Motion | Moving component, joint, travel and required clearance | Interference along the supported path |
| Strength | Material, supports, loads and allowable deflection | Solver status, stress samples, displacement and convergence |
| Thermal | Materials, heat sources, cooling and limits | Temperatures and boundary assumptions |
| Throughput | Cycle times, demand, buffers and interruptions | Bottleneck, waiting, output rate and sensitivity |

A planned test or a chat explanation is insufficient evidence. Check the tool result. Unavailable cases need another method or a physical test. Inspect overlays visually. They compare uniformly fitted silhouettes to drawing ink and can miss interior features, scale errors and misregistered crops.

**Review in chat** lets you ask whether a flagged opening is intentional. A through-hole drawing and a requirement for an isolated cavity can conflict. State which must take priority before revising.

For a local alternative, choose **Test → Review bore openings…**. Pick a single-solid STEP or a current exported STEP. Select only the openings you want isolated. Confirm the nominal center wall in mm and press **Preview isolation**. **Save STEP and measurements…** creates a new folder with a separate STEP, before and after views and a JSON measurement record. This deterministic MCP action uses no model calls and does not apply changes. It supports centered, perpendicular holes into a larger cylindrical bore away from its ends. The preview has flat bottoms. Check thread engagement, tooling, tolerances and intended flow before accepting it. The 1 mm default is a review threshold only.

The screen samples centerlines of round features. Its bounded search can skip features or report intentional ports. It cannot establish minimum wall everywhere, strength or manufacturability.

## 4. Hand off the design

Use **Deliver** to copy the goals, option evidence and warnings. Review **Files & exports**, **Parts & cost** and **Revision history** for the accepted revision. Confirm output units, revision and quantity. Distinguish an estimate or preview from approved files.

## Local interfaces and tests

The native chat profile offers `propose_design_goals` and `inspect_design_goals` over MCP. They use project and revision checks. Use labels starting with G1, G2 and so on in `set_brief_checks` to match a signed measurement to a priority. The model associates the checks with the goal, so inspect that association as well as the measurement. Unsupported evidence remains unverified. Goals are local to the project chat on this Mac.

The local file reviewer accepts a single user-selected STEP and a new destination directory. Without `--isolate` it only lists findings. Review the IDs and confirm design intent before creating a separate option. The text records your decision. The selected IDs and target control the geometry.

```sh
app="/path/to/Outpace.app/Contents/MacOS/McCAD"
"$app" --goal-preview part.step review
"$app" --goal-preview part.step isolated --isolate H1 --wall 1.5 --message "Keep this opening separate from the main bore."
```

For development, use `python -m mccad.partition_preview` with the same arguments. Run `python -m pytest -q tests/test_goal_design.py` in the project environment and `bash desktop/verify-goal-design.sh "$(mktemp -d)"` on macOS. See [paired drawing trials](../examples/benchcad/README.md) for the separate opt-in evaluation adapter.

## Repeat the Mac test

The desktop connects to a scoped stdio MCP process using `McCAD --goal-session --source part.step --directory NEW_DIRECTORY`. The user tools are `review_step`, `compare_paths`, `revise_from_markup` and `approve_design`. The separate model process exposes only `preview_blind_holes`. Provide the current revision, selected hash and explicit confirmation when approving. Keep user approval tools outside any model configuration.

The optional test exercises the real New Design route and captured WebKit panel. It drives the app controls as a test user and substitutes a specified STEP for the system picker. The test-only target uses a new workspace, a compatible bundled Mac runtime, Swift, ffmpeg, ffprobe and the macOS Samantha voice. The script sends one marked section to the signed-in Codex account and **automatically approves a test copy**. Use only an authorized evaluation file with the matching two 8 mm openings and a bore 8.95 mm below the entrances. Never use a production handoff directory. No benchmark data ships with the product.

```sh
bash desktop/verify-goal-journey.sh /path/to/Outpace.app "/private/test/Axle housing.step" /private/test/new-run
```

The video condenses processing waits. See the saved review.json for MCP tool timings. The test driver and synthetic pointer are excluded from normal builds.

### Check the workspace flow on macOS

With the project Python environment active, run `bash desktop/verify-environment.sh /Applications/Outpace.app /tmp/outpace-check-$$`. The check exercises multiline input, exports native screenshots, changes panels and selects two example concepts through the packaged MCP server. The first pass uses sketches. The second builds a pivot arm and a drive wheel with the CAD kernel and checks the visible run after each selection. These are individual parts from a synthetic can-opener review. It uses the checkout’s SwiftUI source with a fresh output folder. It never opens a personal study or requests a model generation.

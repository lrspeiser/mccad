# Outpace

[outpace.is](https://outpace.is/) · **[Download Outpace for Mac ↓](https://github.com/lrspeiser/mccad/releases/download/mac-v0.19.35/Outpace.zip)** · Apple silicon · macOS 14 or later · [Version 0.19.35 release notes](https://github.com/lrspeiser/mccad/releases/tag/mac-v0.19.35)

Describe a part or assembly in chat. Outpace builds a 3D model, checks the geometry, and lets you revise it before you export a STEP file. You can watch the work in the Mac app or let an agent run the same CAD engine through MCP or HTTP.

[Watch a design go from blank project to STEP](examples/milestones/40-project-setup.mp4) · [Try a sample project](examples/sensor-fixture.mccad) · [Browse all examples](EXAMPLES.md)

**Engineering guides** · [Draw a part, trace a product photo or compare robot hybrids](docs/vision-and-robots.md) · [Watch five new CAD checks and get the STEP files](docs/validation-cycle.md) · [Seven engineering walkthroughs and review files](docs/engineering-cycle.md) · [Compare hundreds of alternatives over MCP](docs/agent-studies.md) · [Watch Outpace catch a collision](examples/milestones/54-fixture-study.mp4) · [What still needs work](docs/primary-cad-gaps.md).

## Share a project in 0.19.35

Choose **Files → Shared with me → Continue with GitHub**. GitHub CLI and Grotto Link are built in. Review the GitHub CLI permission request, which can cover private repositories, organization reads and gists. Local CAD still works without signing in.

Open a saved design and choose **Share** to create a private GitHub project. Invite your teammate by GitHub username. Compare fingerprints and approve the new Mac. The team can sync CAD history, brief notes and optional attachments. Chat stays on each Mac. New shares have automatic sync selected. A private encrypted copy on GitHub lets an offline teammate catch up later.

**Distributed compute starts off.** Approve it on each participating Mac to compare masses at several sketch dimensions or split the carrier benchmark. No paid machines are requested. Project sharing is experimental and supports native main-branch designs with encrypted snapshots up to 32 MiB. The walkthrough used two clients on one Mac. Testing on two physical Macs remains open.

**Delete** moves a project to Trash. Removing the last design leaves Files empty. Use **New** to start another project or **Trash** to restore one.

[Watch the 38-second walkthrough](examples/milestones/99-grotto-sdk.mp4) · [Sharing, compute, MCP and API guide](docs/distribution-sharing.md#share-a-native-project-in-outpace-01935) · [Earlier conflict and recovery walkthrough](examples/milestones/98-project-sharing.mp4)

## Results in CAD Chat in 0.19.72

Follow the conversation as the design develops. Brief changes, findings, illustrations, options and planned checks appear as they arrive. Try the illustration controls in chat. Select **Enlarge** to move the same live illustration to the right, then **Close** to bring it back. Click a concept picture for a closer look. This leaves the design choice and CAD untouched. When Outpace posts to another topic, a short preview stays in the original thread. Select the button below it to open that conversation. **All messages** includes the full post once. Select the status line during a run to inspect tool calls, retries and timings.

## Research in CAD Chat in 0.19.71

Start a new design with **⌘N** and describe what you want to build. In Agent mode, Outpace looks for the conditions that could change your design. It shares findings with source links, sketches and available reference images as it works. Select an initial direction or type a reply. **Reply now** sends it to the running Agent in this thread. If that turn closes, the message stays in the normal follow-up queue. A choice expresses a preference. It does not apply CAD.

Click a reference to enlarge it. If the image cannot load, open its source. The sketches are provisional and may change when better information arrives. To skip this step, say so in your message. To disable public web research for Agent chats on this Mac, turn off **Research new designs on the web** in Conversation settings. Reference images load from the linked sites and small previews stay in the project transcript.

## CAD Chat and Goal Based Design in 0.19.60

Use **Choose & build CAD** for a matched decision in Agent mode. The sketch stays visible during the build. Checkpoints show intermediate geometry. Select **+ Add** in the sidebar to start a subsystem, independent prototype or final candidate. Open **More topics** under a design to discuss tests. **Copy thread** copies that conversation. **All messages → Copy all** includes every topic in the current design. Select a part to open its controls beneath the CAD. **Versions** stays in the canvas. In **Make → Start assembly**, switch between assembled and exploded views or isolate a part. See [the walkthrough and MCP controls](docs/outpace-navigation.md).

Press **⌘N** and describe your design in CAD Chat. Use [Files](docs/outpace-navigation.md) to switch projects or [rank product goals, compare options and mark up drawings](docs/goal-based-design.md). The dark workspace uses teal controls. Inspect a single STEP, compare bore sections, mark up the alternative and ask Astra to revise it. Approve the checked design copy or continue in chat. The [paired drawing trials](examples/benchcad/README.md) are an optional private evaluation. These features are in the development build.

## A smaller download and Empty Trash in 0.19.32

The Mac installer is now a 138 MiB ZIP. Outpace fetches engineering libraries from GitHub when you first need them. For example, making a STEP file downloads about 212 MiB of geometry tools. To prepare for offline work, choose **••• → Engineering Libraries** and download the tools you need. All six libraries together are about 368 MiB to download. The app checks the files before using them. No GitHub account is required.

To permanently remove local project data, choose **Files → Trash → Empty Trash…**. Check every name before confirming on your Mac. This deletes the listed entries, including associated chats, revisions, sketches and unshared attachments. Original files outside Outpace, shared sources and engineering libraries stay in place. There is no undo.

[Watch Empty Trash and Engineering Libraries](examples/milestones/97-files-libraries.mp4) · [Read about downloads, costs and sharing](docs/distribution-sharing.md)

## A clean workspace in 0.19.31

Use the trash icon beside a file to move just that design branch, STEP placement or review to Outpace Trash. To test from scratch, choose **Files → Start Fresh…** and confirm the count. Outpace opens one blank **New Design** with an empty chat. Recover individual files or **Restore All** from **Files → Trash**. These actions keep the project data on disk and leave your original files and settings intact.

[Watch the Mac test](examples/milestones/96-files-trash.mp4) · [See how storage, recovery and MCP work](docs/design-studio.md#start-fresh-and-restore-projects)

## Drawing and 3D CAD in 0.19.30

Choose **Files → New** and switch the canvas to **Drawing**. Draw a box in Top, add an oval inside it and choose **Dimensions**. Set width to 80 mm, depth to 45 mm, height to 8 mm and diameter to 6 mm. Click **Build solid**. The CAD engine works locally without a chat call.

Change a teal dimension in any view and press Return. Outpace rebuilds the preview and redraws all three views. Choose **Apply this option** to save a revision and export STEP. Switch back to **3D CAD** to orbit the model. For rough ideas, use **Generate with chat** to share the drawing, notes and relevant project context with your configured model. Each drawing stays on its message. Use **Pin** to include it in later messages in this chat.

[Watch the canvas and dimension edits](examples/milestones/94-linked-dimensions.mp4) · [Open the first STEP](examples/sketch-chat/constraint-start.step) · [Open the final STEP](examples/sketch-chat/constraint-finish.step) · [Try it through MCP or HTTP](docs/sketch-chat.md)

**Open an existing design.** Edit supported native feature dimensions or draw over a projected view. On imported STEP assemblies you can measure the overall spans and save markup with the placement revision. The imported spans are read-only.

**Bring a manual.** Use the paperclip → **Attach reference…**. Outpace searches embedded text and runs local OCR on pages with no text layer. Chat can cite the page used. Verify OCR dimensions against the original. Reattach older files to refresh their index.

## More ways to use Outpace

**One project, one canvas.** Start with **Files → New**. Switch between Design, Options, Simulate, Checks, Electrical, Parts, Make and History while keeping the model and conversation in view. A numbered badge opens a summary of changes for that section. Chat uses the active tab, selection and structured view state to understand phrases like “this part.” Press Control-Z or Command-Z to undo a placement.

**Try a real STEP file.** [Open the electronics enclosure](mccad/studio/assets/enclosure.step), pick its lid, compare 440 placements and check the path. Sketch a wire between two parts. Use **Make** to save a selected component for slicing or record how many items you have. [Watch the Mac walkthrough](examples/milestones/90-project-workspace.mp4) · [Follow the steps and see limits](docs/design-studio.md). Imported STEP files have their own chat and placement history.

**Choose a manufacturing workflow.** On an editable project, Make can draft requests for drawings, machining studies and fabrication packets. The drawing and CAM tools require compatible geometry and setup data. The shop review process gates machine code. See [available MCP operations](docs/mcp-hooks.md#active-desktop-file).

**Design from a throughput goal.** [Compare flow layouts in Mac chat or MCP](docs/goal-studies.md), replay finite queues, change the operating cycle and inspect review-only STEP layouts. Try the robot or tea-carton example.

**Find mechanisms without part names.** [Scan an unfamiliar STEP assembly](docs/mechanisms.md) for possible roller banks, shaft and bore fits, spacer stacks and bearing rings. Ask the agent to show dimensioned gaps and open the selected bodies in the Mac viewer. Motion and throughput stay unknown unless you supply operating data.

**Investigate a feed interruption.** [Compare continuous drive with a pause](examples/milestones/88-drive-interruptions.mp4), [screen new guides against installed CAD](examples/milestones/89-guide-clearance.mp4) and [replay a failure at smaller time steps](docs/roller-recovery.md).

**Check an installed roller bank.** [Measure the STEP surfaces](examples/milestones/86-roller-survey.mp4), [compare guide options](examples/milestones/87-roller-table.mp4) and [reproduce the study through MCP](docs/roller-bank.md).

**Check a design against motion.** [Watch three cameras recover a missing marker](examples/milestones/83-stereo-recovery.mp4), [test a stacked load](examples/milestones/84-spatial-transfer.mp4) or [compare roller heights](examples/milestones/85-roller-controls.mp4). [Run the examples and inspect the STEP options](docs/spatial-contact.md).

**Compare a design change with a bench test.** [Match a moving fixture to STEP](examples/milestones/80-registered-links.mp4), [align motor data](examples/milestones/81-telemetry.mp4) and [compare guide shapes](examples/milestones/82-guide-trials.mp4). [Run both examples through MCP](docs/prototype-studies.md).

**Check a prototype on video.** [Follow a sliding part](examples/milestones/79-video-tracking.mp4) and see where its planned travel hits a stop. [Try your own recording over MCP](docs/video-tracking.md) or [open both STEP revisions](examples/video-carriage.zip).

**See what moves.** [Deploy both intakes](examples/milestones/75-intake-deployment.mp4), [inspect the CAD mounts](examples/milestones/76-hybrid-mounts.mp4) and [trace the game piece](examples/milestones/77-coral-handoff.mp4). [A lower mount](examples/milestones/78-mount-revision.mp4) restores reach but leaves a longer gap to the receiver. [Review the results and use MCP](docs/intake-motion.md), [get the mount STEPs](examples/intake-motion.zip) or [film your own prototype](docs/filming-mechanisms.md).

**Compare real robots.** [Fiddler and Bearracuda](docs/reefscape.md) show how Outpace reads two teams’ STEP assemblies, detects a bumper collision, tries 204 placements with ten support choices each and replays a scoring route. [Watch the intake swaps](examples/milestones/72-intake-swaps.mp4) and [check the simulated route](examples/milestones/73-field-and-fatigue.mp4). The imported fleet tools run through workspace MCP or HTTP. The Mac viewer can open each resulting concept.

**Check a third photo.** In Brief choose **Three views**. Supply a plan, a front view and the right side. [See how the side catches excess material](examples/milestones/70-three-views.mp4). Agents can also combine separately photographed components into one editable assembly.

**Start with a picture.** In **Design**, choose **Draw part** for a closed outline or add a picture. Give Outpace a width, then inspect the CAD overlay before saving. A second front view can reveal a sideways hole that is invisible from above. [Watch the two-view bracket test](examples/milestones/69-two-view-bracket.mp4).

**Try a hybrid.** In **Checks**, compare saved swerve designs under the same width, height and sprint goals. Outpace tries compatible module swaps, flags collisions and compares drive predictions. [Watch two robots become four options](examples/milestones/68-robot-hybrids.mp4) or [download the example CAD and simulation data](examples/vision-and-robots.zip). The drive results use illustrative parameters and have no hardware validation.

## Make your first part

1. **Install the app.** Unzip the download, move the app to Applications and open it. The 0.19.35 ZIP contains `Outpace.app`. Production users can choose **Check for Updates…** in the app menu. If you have the Studio Preview, install the ZIP once to join the production update feed. The viewer and CAD engine run on your Mac. You do not need to host a server.
2. **Choose how to start.** To try a project, open the [sensor fixture](examples/sensor-fixture.mccad) with **Open CAD**. To design in chat, install [Codex](https://developers.openai.com/codex/quickstart), sign in with ChatGPT and choose **ChatGPT via Codex**. Each send shares relevant design context with OpenAI and uses your plan.
3. **Start a project.** Choose **Files → New**. In CAD Chat, paste the request below and press Return. Shift-Return adds a line.

> Make an 80 × 45 × 8 mm rectangular plate from 6061-T6 aluminum. Put a 6 mm through-hole at the center, 40 mm from the left edge and 22.5 mm from the bottom. Show me the preview and verify the dimensions.

4. **Inspect the result.** Choose **View**, drag to orbit and scroll to zoom. Check the plate dimensions, bore diameter and material. If a check fails, ask Outpace to explain the mismatch. An open check means the result still needs evidence.
5. **Try a revision.** Ask for the change below. Choose **Apply** on the option you want once its required checks pass. **Make → Show STEP in Finder** reveals the exported solid in Finder. **Make → Save editable project…** keeps the editable design and revision history in a portable `.mccad` file.

> Enlarge only the hole to 8 mm. Keep it centered, preserve the outline and thickness, and tell me how the mass changed.

A **preview** is a proposed change. An **accepted revision** is the saved design. A **shop release** has its own drawing, inspection and approval steps. A successful STEP import establishes what the file contains. It cannot establish fatigue life, electrical safety or performance under real loads.

## What happens when I change a part?

[Move a bore after planning the cuts](examples/milestones/66-machining-replay.mp4). Outpace catches where the old plan would cut the wrong material. [Try moving a slide around a cable](examples/milestones/65-placement-search.mp4). Of 300 positions, 56 cleared the modeled requirements. Another 45 looked clear until the slide moved. [Download the editable examples, all 300 STEP files and check results](examples/validation-review.zip). These experiments require the development preview.

## What can I make?

| Try this request | What to inspect | Example |
| --- | --- | --- |
| “Fit a pump, controller and sensor on one plate. Keep a 12 mm service gap.” | Device footprints, hole coordinates, plate mass and stock cost | [Editable input](examples/synthesis/lab.json) · [Layout](examples/synthesis/results/lab-layout.svg) |
| “Raise a monitor above my laptop. Compare the options by weight and stiffness.” | Screen clearance, assumed loads and deflection | [Monitor stand](docs/stand.md) |
| “Make this bracket lighter. What happens if one fastener loses clamp load?” | Bolt loads, failure assumptions and the worst case | [Joint replay](examples/milestones/28-bolt-joint.mp4) · [Structural analysis](docs/structural-analysis.md) |
| “Move the board connector so I can insert the plug. Compare two cable routes.” | KiCad placement, connector access, bend clearance and DC voltage drop | [Board fit](docs/eda-fit.md) · [Harness replay](examples/milestones/34-harness.mp4) |
| “Build a four-module swerve chassis with a removable belly pan.” | Vendor fit, fastener interfaces, drawings and parts to buy | [Fitted drive](EXAMPLES.md#build-the-swerve-base-with-controls-and-bumpers) |
| “Open this STEP assembly and show which parts collide after I move the bracket.” | Imported occurrences, changed placements and interference volumes | [Assembly editing](EXAMPLES.md#edit-imported-assemblies) · [Side-by-side replay](examples/milestones/39-viewer-comparison.mp4) |

![Example plate showing three device footprints and their mounting holes](examples/synthesis/results/lab-layout.svg)

Give the agent dimensions, units, intended loads and fixed interfaces when you know them. Ask it to state the assumptions it made. Automated searches use supported design families. Detailed vendor fit requires the corresponding catalog CAD. Missing prices, unmodeled cables and untested loads remain open.

## What is available today?

**The Mac download** includes the local engine, viewer, project chat, editable previews, STEP export and an MCP connector. Open **Connect agent** to copy the configuration for an external chat client. Turn on **Follow agent** to see new CAD in the window. [Mac guide](docs/mac-app.md) · [Troubleshooting chat](docs/chat-providers.md)

**The project sidebar** brings the brief, options, checks, vendor pricing and history together. This build also supports queued follow-ups, a GPT model selector, before-and-after review, retained failed fit checks, dimensioned motor clearance and electrical planning. [See the X2i design and its limitations](https://github.com/lrspeiser/mccad/blob/main/docs/x2i-workspace-qualification.md)

### Review a change

Start a project and describe the change in chat. The sidebar keeps the brief, choices, checks, electrical plan, cost and history next to the same viewer. Try this on a fitted X2i base with the WCP module file available.

> Lay the battery flat. Keep the same frame and motor positions. Show the old and new designs side by side, highlight interference, and measure motor clearance from the floor.

While Outpace works, send another message with **Queue**. Choose **Stop** to end the current turn and pause pending messages. Use **Checks** to compare the previous model with the preview. Open **History** to inspect a rejected fit. In **Electrical**, choose **Show wires** or select one link to see its planned path. A wire overlay shows the intended connections. Inspect physical routing separately.

> Keep the design unchanged. Review the saved power and CAN plan, list any missing inputs for voltage drop, and ask me for the first one.

For a review question, asking Outpace to use the saved result can save more time than switching models. [See the model timings, a worked voltage-drop example and the MCP requests](https://github.com/lrspeiser/mccad/blob/main/docs/engineering-review.md).

## Work with other people or an agent

- **Share an editable design** with a [portable project](docs/portable-projects.md). Use [branches and merge](docs/branch-merge.md) for independent edits or [private team review](docs/team-review.md) for shared access and approvals.
- **Buy and fabricate parts** with [parts lists and supplier references](docs/vendor-bom.md), [tolerance checks](docs/tolerance.md), [CAM simulation](docs/cam.md) and [shop packets](docs/shop-release.md). Verify current price, availability and fabrication assumptions before ordering.
- **Automate a study** using [MCP tools](docs/mcp-hooks.md) or the [HTTP contract](docs/openapi.json). For example, send the [fixture brief](examples/synthesis/lab.json) to `design_synthesize` or `POST /v2/synthesize`. Inspect the rejected candidates and retrieve the selected bundle if a design meets the limits.

## Run the engine from source

Install [uv](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs/). From the repository root, run this small lab fixture study. The first run installs dependencies and compiles the model engine.

```sh
uv sync --locked --python 3.11
cargo build --locked --release
uv run --locked python - <<'PY'
from pathlib import Path
from mccad.synthesis import Synthesize, synthesize

request = Synthesize.model_validate_json(Path("examples/synthesis/lab.json").read_bytes())
result = synthesize(request)
print(result["outcome"], result["screen"]["screen_passed"])
if result["bundle"]:
    print("out/v2/" + result["bundle"]["run"])
PY
```

For a local MCP server, run `uv run --locked python -m mccad.mcp`. For local HTTP, set `MCCAD_TOKEN` and run `uv run --locked python -m mccad.http`. [API and revision guide](docs/revisions.md) · [Architecture](docs/architecture.md) · [Engineering models](docs/engineering.md) · [Roadmap](docs/roadmap.md)

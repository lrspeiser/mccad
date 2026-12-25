# Test a new design through native CAD Chat

Run this from the project root on macOS with the project Python environment active.

    bash desktop/prepare-user-mcp.sh /Applications/Outpace.app /tmp/outpace-user-$$

Start the printed command as a local stdio MCP server. Its first argument after the script is the test folder. Reuse that folder to resume the same session after closing its test window. The single test host uses the checkout's SwiftUI controls and the installed engine. Match the source to the installed version. No app is installed or restarted.

1. Call **user_view** with **show** set to true to bring the isolated window forward. Check the returned project, message count and running state before sending a new message.
2. Call **user_message** with **text** set to exactly the user's words. This is a real ChatGPT via Codex turn on the signed-in subscription. It can consume plan usage. The helper has no Apply action.
3. Poll **user_view** for turn completion. Set **capture** to a short filename stem to save a screenshot in the test folder. When available, SceneKit's 3D view is saved separately with a -cad suffix. A macOS window capture can omit GPU layers.
4. To read a transcript or check results, connect to the installed Outpace executable with the --mcp argument, MCCAD_OUT set to the test folder's workspace subfolder and MCCAD_STUDIO_DIR to its studio subfolder. Use **project_chat_read**, **project_timeline** or **workflow_read** for the returned project on main. Verify the same active project with **viewer_context** before focusing a panel.
5. For a structured question only, set **answer** to its exact prompt and **text** to the user's answer. For ordinary chat questions send just **text**. When someone is interacting with the window, check for an intervening reply before sending anything.

6. For the early shortcuts call **user_advance** with the project and current workflow version. Use **concepts** for Show options now. To test Yes, start designing, focus **design**, verify the panel with **user_view** and use **draft**. Both actions use the same chat controls and provider as the native flow. Check the saved review or preview after completion. Neither action applies a change.

This workspace is separate from the regular Files list. The window stays visible when the client disconnects. Close it after the last turn. Use one client for a test folder at a time.

## Restore an existing conversation

Finish a chat that reports steps and disconnect its hidden test host. Restart the MCP server with the same test folder. Poll **user_view** without sending a message. Its **activity_steps** should match the saved **project_chat_progress** count once restoration completes. The host checks that updates are published on the main thread. Switch to Environment, Options and Simulate with **workflow_focus**, verify the panel with **user_view** and compare **project_chat_read** before and after. Repeat from a cold launch to catch startup races.

## Compare persistent Agent and Guided

Start with two new folders prepared by the command above. Replace the two sample messages with your own. Each mode uses the same desktop Codex default. Keep personal context off for a controlled test. Running these commands uses your Codex subscription.

    app=/Applications/Outpace.app
    parent=$(mktemp -d)
    first='I want to design a desk lamp'
    second='Make it a freestanding adjustable lamp. Proceed to an editable assembly preview. Label assumptions, flag untested behavior and leave Apply to me.'
    for mode in agent guided; do
        bash desktop/prepare-user-mcp.sh "$app" "$parent/$mode"
        python desktop/tests/compare_chat_mcp.py "$app" "$parent/$mode" "$mode" "$first" "$second"
    done

The helper uses **user_mode**, **user_message** and **user_view**. For a structured decision it reads the exact pending prompt from **project_chat_read** before answering. It records per-turn elapsed time from Send through idle, polling every 0.8 seconds. Each JSON file includes the prompt, observed activity, native chat and workflow. Keep that folder private. An error ends the test and stays in the record.

To test persistence, send the first message alone, let the host close, and run the helper with the same folder and mode, the next message, and **--resume --prefix next-**. Verify a linked thread, a resume event and a recalled fact. **user_reveal_visual** scrolls to the latest inline drawing or comparison. Read **visualRects** from **user_view**, then use **user_click** in window points on a thumbnail or an inline control. Check **expandedVisual** after Enlarge, then Close. Allow WebKit to paint after each resize and check that the selected step survives. **user_visual** exercises the older standalone illustration window. Pass a capture name and optional normalized x and y coordinates to click a control. The native window renders the sandboxed page.

Use **--resume --gallery --prefix view-** without a message to cycle through saved checkpoints and options using **user_preview**. This changes the visible selection in the isolated folder. It requires no model call and never applies CAD. Report the initial run and any retries separately. A clean static fit or a rendered illustration cannot demonstrate function.

After capturing both galleries, generate a local report from the two test folders. The report embeds the screenshots and text, so review the contents before sharing. The optional **--agent**, **--guided** and **--notes** arguments accept observations for the reader.

    python desktop/tests/compare_report.py "$parent" --title "Desk lamp trial"
    open "$parent/comparison.html"

## Test the first screen

To cover the window a new user sees, use a clean folder and the native composer. **user_new_design** invokes the File menu command. **user_type** requires a visible, empty CAD Chat input. **user_return** sends the typed text, consuming a model turn. These steps run before the regular transcript and brief checks.

    dest=$(mktemp -d)/new-design
    bash desktop/prepare-user-mcp.sh /Applications/Outpace.app "$dest"
    python desktop/tests/chat_start_mcp.py /Applications/Outpace.app "$dest" "My design should fold flat."

Without **--send**, this captures the empty and filled composer without spending a model turn. Add **--send** in a fresh folder to verify the transition to chat, inspect Environment through **workflow_focus**, and check that exactly one user message reached the Agent thread.

## Record a markup from CAD to chat

Start **user_record** with a fresh folder. Use **user_view** to locate the part and the right-side controls. **user_drag** takes 2–180 coordinate pairs in points from the top left of the current window or sheet. Use a path over the 3D view to orbit the part. The pointer and events stay inside the test host.

Choose **Drawing → Mark up view**. Click the pen color, then use **user_drag** with a path around a feature. Verify the capture shows one model and a visible stroke. Click **Optional note for chat** and call **user_sketch_note** with the desired change. Check the note and click **Generate with chat** once. This click consumes a model turn. Verify that **markupMessages** increments and **markupPinned** stays false. Send a short follow-up with **user_type** and **user_return** and verify the revised geometry and absence of a fresh sketch in the new turn's context. In a separate test, turn on **Pin** and verify **pinNextMarkup** before sending. Check **markupPinned** after send, on return to this chat, and after **Unpin**. A pin only applies to this topic and revision. Stop recording with an empty folder name.

## Check conversations and selections

Use `navigation_mcp.py --clicks` with a private single-preview fixture. It checks the left rail and expanded topics, an individual copy button, native Select All and the thread and project copy actions. The test host uses a private pasteboard. `user_copy_transcript` returns a digest and length.

Click **+ Add** in a project with CAD. Use `user_design_name` to name the subsystem, then click Create. Wait for a new project and verify `designParent`, `sourceRun` and `viewedRun` through `user_view`. Repeat under the subsystem with Prototype. Type a draft, return to Main and open the prototype again. The main run and transcript should be unchanged and the prototype draft should return. These previews rebuild locally and consume no model turns.

## Check live Agent updates

Prepare a new isolated folder, then run the test below. It uses one real Codex turn and asks for two short updates to make the intermediate states observable. The number and timing of comments in normal chats depend on the model.

    app=/Applications/Outpace.app
    folder=$(mktemp -d)/chat
    bash desktop/prepare-user-mcp.sh "$app" "$folder"
    python desktop/tests/chat_updates_mcp.py "$app" "$folder"

Inspect the working, finished and reopened screenshots. The first comment stays above the second, and the final recommendation has its own heading. Each comment is copyable. On macOS 15 or later, scrolling up pauses automatic scrolling. Use **Latest** to catch up.

**project_chat_read** includes these assistant messages in order with **progressUpdate** set to true. Consumers looking for the final response should skip them. Tool activity remains available separately through **project_chat_progress**. Conversations saved by older builds can only show the messages they recorded.

## Check a build guide in Make

In a disposable project, start with one completed CAD preview and no guide. Run the following with the folder containing that project and its native test host. The first invocation sends one real Agent request. The second only reopens Make.

    python desktop/tests/make_guide_mcp.py /Applications/Outpace.app "$folder" --generate
    python desktop/tests/make_guide_mcp.py /Applications/Outpace.app "$folder"

The test uses the desktop MCP tool **viewer_make_guide** with the visible project, branch, run and explicit confirmation. It presses the same button as **Make → Generate build guide**. A queued command is not a saved guide. Check the receipt with **viewer_context**, then **project_chat_progress** and **make_guide_read**. Inspect the two screenshots. In CAD Chat choose **Make**. Expand Buy or Make for the sourcing details. Press **Start assembly** and **Next** to watch the relevant parts highlight. Click **Files** in the left rail, then click **Make** again to return to the thread. The test-only **user_click** uses window points from the upper left of the isolated window.

Guides apply to one product and one saved CAD result, including previews. Quantities come from its bill of materials. Each guide is a draft. Review the proposed routes, dimensions, hardware, checks and warnings before making anything. A new review or brief requires regeneration. Changing a one-unit choice in Parts requires pressing **Regenerate build guide** to send the choice to Chat. Keep tool and test references separate from purchases.


## Check versions in CAD Chat

Use a project with two completed previews. Check the **Versions** menu beside the CAD chat. It excludes intermediate poses, other projects and other branches. Use **project_timeline** to identify a saved option, then **viewer_cad_version** with project, branch and run. Check its receipt and the visible run with **viewer_context**. Check that the earlier preview is view-only. Return to the current version and compare the messages, pending options and revision returned by **project_chat_read** before and after. Switching is for inspection within one conversation. It never commits a preview or creates a separate chat.

### Final assembly from linked subsystems

Use the native MCP test host in disposable workspaces. Send a brief with independently testable functions and explicit interfaces. After any higher-priority design question, look for **Create a separate chat for a subsystem?** in **Main design**. Choose a suggested name or focus the field and type a custom one with **user_design_name**. Check that selecting a name alone creates nothing. Before CAD, **Start planning chat** shares the brief only. Planning threads are excluded from fit checks. Verify **Keep together** dismisses the invitation even after reopening, and that a single coupled mechanism with multiple joints gets no automatic invitation.

With editable assembly CAD, choose **Create copy**. Use **Main design** in the child to return and repeat for a second subsystem. **Add → Subsystem** remains available even without a suggestion. Choose the editable copy option there to include the subsystem in later assembly checks. Send an edit in each child using **user_type** and **user_return**. Confirm **user_view** reports new saved versions. Capture a frame during processing and check for inline steps in the active transcript without pressing any activity link.

Return to **Main design**. Verify the expanded **Final assembly** choices appear directly in chat without opening a sheet. Check the active project and the version button labels. Select versions using **user_click**. **Keep as shown** preserves the visible parent's geometry. A pick contributes every CAD change made since that subsystem was copied, including edits outside its focus. Prototype versions are grouped with their subsystem. The parent supplies project metadata. There is no picker on a single solid, or without two visible subsystem groups with CAD.

Use **Check fit & motion** and wait for the new chat message. Verify **project_chat_read** includes a Design update with the exact choices and outcome. Expand the result for details and return to versions. The desktop sends **assembly_compose_preview** the parent and selected project, branch, run and revision identifiers. Verify that incompatible variants block opening a final and that changing a pick invalidates the result. Choose compatible variants, check again and select **Open final candidate**. Read the new conversation with **project_chat_read**, including the **checks** topic. Verify original runs and versions are unchanged. Reload and confirm the selected versions and evidence remain attached to the final thread.

Checks include the native mate solve, preserved connections, static interference and discrete joint travel on reopened STEP geometry. Each coordinate moves independently, using six intervals across finite limits or 45° steps on unrestricted rotations. Unbounded translations and excess travel samples are reported as incomplete. A passing preview cannot establish continuous or simultaneous motion, manufacturing tolerances, strength or real-world function. Applying a preview is a separate user action.


### Updates and generated files

In an isolated workspace, open a topic with an unread count, return to **Main design** and reopen that topic. Only its badge should clear. Verify the previous update after relaunch. Recent activity sorts the compact topic list. **More topics** shows the full directory in a fixed order.

Ask for a printable file for one part of the current preview using **user_type** and **user_return**. Use **user_view** to confirm the reply followed the progress steps and the file appears with **Save 3MF…**, **Open in Bambu Studio** and **All files…**. In the sidebar open **Generated files** under **All messages**. Confirm the same file and version appear there. Verify the name and hash against the manufacturing receipt in **project_chat_read**. Check that a project without exports has no such row. **Files** remains the project library. The 3MF is unsliced. Opening it in the slicer never sends a job to the printer.

### On-demand project conversations

Use an isolated native user MCP session for regression tests. Ask for a specific
test plan for a single piece. Check that a substantive plan appears in Testing and
the agent skips empty procurement and assembly lists. In a separate multipart
design ask for bought hardware and an assembly sequence. Follow the Purchasing
and Assembly shortcuts from Main design, ask a follow-up in each, and reopen
the project. Confirm that reading a badge leaves its chat available and that a
long, collapsed summary still copies in full. Compare the visible run before
and after. The scoped agent tool is `post_design_update`. It posts text only.
`workflow_focus` and `project_chat_read` accept `testing`, `purchasing` and
`assembly`. The stored Testing topic remains `checks` for backwards compatibility.

For an explicitly requested test on the real installed app, compile
`desktop/tests/InstalledChat.swift` with swiftc, then run the stdio MCP server
`desktop/tests/installed_user_mcp.py` with the executable path, project, branch
and run as arguments. The test client has read-only `user_view` and
`user_capture` tools. The latter requires screen recording access and captures
the single Outpace window. To send one real chat, pass a UTF-8 file containing
the intended message as the final argument and call `user_send`. With the same configuration, `user_show` brings the pinned idle design to the front. The helper uses
Accessibility to type into an empty native composer and press the matching
Design Send button. It can consume a model turn. A failure after typing can
leave an unsent draft. Check the window and transcript before retrying. The
helper is separate from the shipped agent and is never registered in its tools.

### Choosing a destination

Ask in ordinary language how to test the design, what to buy, or how to put
it together. A substantial answer for one topic should open that conversation
after the turn finishes. Check the selected tab before using workflow_focus.
Try a short quantity follow-up in Main design. It should stay there. Repeat
with a saved draft in Parts and ask for a detailed bill of materials. Check that
the reply appears in Parts, Main stays open and the draft is intact. “Keep this
inline” should disable the posting tool for that turn.

The chat profiles share a routing table in mccad/chat_routing.py. Each registered
tool has a default for substantial results. The agent can pick another relevant
destination based on user intent. Native controls and progress stay attached
to the action. Mixed requests get separate posts when the agent can separate
them. A single combined answer stays together. Use tests/test_chat_routing.py
to check registration, the natural-language examples and the routing policy.

For an authorized rerun of an identical request, pass the SHA-256 hex digest
of the current project_chat_read messages array after the prompt filename.
Use json.dumps(messages, sort_keys=True) encoded in UTF-8. Any intervening
change invalidates that rerun. The default still rejects duplicate prompts.

### Timing the first useful reply

Keep the installed test client connected from Send through capture. On an idle
project with a preview open in Main design, ask a normal advice question using
the default Astra Agent. Record the returned `pressedAt` time. While the draft
is empty, use `user_capture` on that same window. Check the actual image for a
recommendation. A spinner or a statement of intent does not count. Compare the
image time with the new message's `recorded_at` via `project_chat_read`. The
preliminary message has `quickModel` and `progressUpdate` and stays out of the
decision history. Check the final reply and any topic post separately.

Luna uses an additional, ephemeral Codex request for eligible questions. The
conversation settings info popover has a switch to disable it. A slow, missing
or inconclusive response leaves the normal Agent conversation in place. Stop
should end both requests. Repeat with the switch off and check for no quick
message. To intentionally repeat an existing question on an authorized project,
pass the SHA-256 of Python's `json.dumps(messages, sort_keys=True).encode()` for
the exact pre-test transcript after the message file argument.

## Compare single Astra and parallel design

Use the same brief, model, effort and two new folders. These are real subscription turns. A parallel turn can use up to three additional Astra requests. For a complex assembly the lead can assign independent parts, build its own core and integrate proposals. Simple designs can stay with one agent even with parallel design enabled.

    app=/Applications/Outpace.app
    parent=$(mktemp -d)
    brief='Build an editable articulated desk lamp from scratch with a weighted base, a pivoting arm and a removable shade. Assume dimensions, show the first CAD checkpoint early, check motion and fit, and finish with one preview. Do not apply or export.'
    for mode in no-parallel-design parallel-design; do
        bash desktop/prepare-user-mcp.sh "$app" "$parent/$mode"
        python desktop/tests/compare_chat_mcp.py "$app" "$parent/$mode" agent "$brief" "--$mode"
    done

Compare **turn-1-first.png** and **turn-1.png**. **first_visible_cad_s** measures time from Send until a native CAD capture succeeds with 0.8 second polling on an initially empty canvas. Check the image yourself. **elapsed** ends at the first idle poll. Inspect **progress.activity.steps** for designer jobs and **progress.activity.usage** for the last token counts returned per participant. Cached tokens are part of input and reasoning is part of output. Missing usage is unknown. These counts do not report subscription charges. Compare the actual geometry, motion checks and remaining assumptions independently of chat claims.

Use **project_chat_preview** in desktop MCP with the project, branch and the ID of a returned chat checkpoint or option as **run**. It reads the signed geometry and checks without applying a version or changing the window.


## Compare personal plan strategies

`plan_trial_mcp.py` drives the native test user and the desktop MCP in separate temporary projects. Build the UserChat test executable from the matching sources first. Keep the output outside the repository. Each run needs a fresh directory. Use the original 2025 REEFSCAPE manual. The script validates the PDF digest, the empty project, the only attachment, the model setting and disabled research.

```sh
python desktop/tests/plan_trial_mcp.py --provider codex --host "$TEST_HOST" \
  --app /Applications/Outpace.app --output "$PRIVATE_OUTPUT" --manual "$ORIGINAL_PDF"
```

The default imports the manual only. Add `--live` to actually send the prompts using your signed-in client. Repeat with `claude` and `gemini` for other providers. Both modes run in sequence unless you specify `--modes economy` or `--modes includedMax`. Check account limits and disable paid overages before starting. A provider may still know facts from its training. These runs test source access through the app. No other design or reference CAD is supplied.

Treat local traces, screenshots, transcripts and attached documents as private. The test ends after three messages or a reported error. A completed script does not establish that an assembly works or that any subscription was exhausted.

Run `python desktop/tests/plan_report.py "$PRIVATE_OUTPUT"` to create a local `Comparison.html` and `measurements.json`. Keep the run folders beside them. The report links the actual native screenshots and chat snapshots, checks the source and prompts match, and estimates relative demand using the rates shown in the report. The sliders are assumptions about a fresh entry subscription. A measured counter from a higher tier is not an entry-plan cutoff.

After a client interruption, use the same command with `--live --modes economy --continue-after-error` (substitute `includedMax` for that run). This reopens the same project over MCP and sends only the remaining scheduled prompts. It requires a matching test host, app, source, prompt list and completed error record. Check the provider's actual allowance before continuing. The first interruption stays visible in the report, which counts time spent on failed turns and records the restart pause separately.

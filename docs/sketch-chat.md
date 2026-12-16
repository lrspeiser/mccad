# Sketch & Chat

[Watch the 49-second walkthrough](../examples/milestones/91-sketch-chat.mp4) · [Original plate](../examples/sketch-chat/before.step) · [Revised plate](../examples/sketch-chat/after.step) · [Traced spacer](../examples/sketch-chat/traced.step)

## Try it on a Mac

Use Outpace 0.19.28 or later. If you have the Studio Preview, download the ZIP and install the production app once. The two use separate app identifiers. Subsequent production releases appear under **Check for Updates…**.

1. Select **Files → New**. In the header click **Sketch & Chat**. Draw with the pen, line, rectangle or oval. For a traced face, draw one closed perimeter first and then closed internal openings.
2. Leave the note empty to let the model interpret the drawing. For scale, give one known dimension. For example, use “80 × 45 mm aluminum plate. Ø6 mm through-hole. Ask me about thickness.”
3. Click **Start modeling**. Outpace sends the drawing, note and relevant project context to your configured chat model. The default uses ChatGPT through your signed-in Codex account. The CAD engine runs locally.
4. Inspect the preview and its assumptions. When a decision appears, click a suggestion or type an answer and choose **Send answer**. You can also continue chatting. Outpace keeps one decision open at a time and carries the selected draft into the next turn. If there are multiple drafts, choose one in **Options**.
5. Review the new geometry. **Apply this option** saves the selected revision and exports STEP and GLB. A failed or unverified requirement may keep a preview from being applied. Correct the request or supply the missing dimensions and have chat check the design again.
6. Rotate the saved model to show the feature, then reopen **Sketch & Chat**. Use a contrasting arrow and a note such as “Enlarge the marked opening to 16 mm. Keep everything else fixed.” The background is the frozen CAD viewport. **Blank** gives you a clean page in this same project. Use **Files → New** if you want a separate project.

Sketch references are local to a project, branch and base revision. Select a thumbnail to review a past drawing. The active reference stays attached to follow-ups until you detach it, replace it, apply a revision or move to another base. Detaching stops future sends of the image and preserves its original chat entry. A new sketch supersedes the old reference.

Markup works on editable Outpace designs and their native previews. Imported STEP files still use the placement editor. A screen arrow identifies a region visually. It does not establish a precise face selection or a 3D measurement. Use a clear view, select the feature when possible, and give critical dimensions. Confirm scale, hidden geometry, material and fit before manufacturing. A projected silhouette check alone cannot establish them.

## Drive the same workflow from MCP

Use the local server configured by **Connect agent**. The following example uses the workspace tool names with their inner request objects. Wrap each object as `{"request": …}` for MCP. Send the inner object alone as JSON for the authenticated local HTTP API. Team credentials do not grant this local model access.

| MCP tool | HTTP POST | Result |
|---|---|---|
| `sketch_submit` | `/v2/sketch/submit` | Stores vector strokes and a flattened reference locally. Returns a signed `sketch` handle. |
| `sketch_read` | `/v2/sketch/read` | Returns the stored strokes. Set `include_png` to true for the composite PNG in `png` as base64. |
| `sketch_chat` | `/v2/sketch/chat` | Uses local ChatGPT via Codex. Returns previews, any checkpoints, one pending `question` or null, and a signed `continuation`. It never commits. |

**Submit the drawing.** Use the [actual three strokes](../examples/sketch-chat/drawing.json) from the second example. Points are pixel coordinates from the top left, with Y increasing downward. Use 64–2048 pixels per side. Tools are `pen`, `line`, `box`, `oval` and `arrow`. The pen accepts a polyline. The other tools use two points. Ink can be blue, red or green. Use at most 128 strokes and 16,384 points overall.

For an existing design, include its current `base` revision. For markup, also include `viewed_run` and `background_png`, the base64 PNG of that view at the declared size. The engine checks project scope, revision and pixel dimensions. The supplying client is responsible for using the correct image and camera for that run.

**Request a draft** with `sketch_chat`. Keep the returned sketch handle unchanged.

```json
{
  "project": "sketch-from-ink",
  "sketch": "<sketch_submit result.sketch>",
  "text": "Trace this face at 100 mm wide. Draft a solid first and ask me about thickness."
}
```

**Answer the question** with another `sketch_chat` call. Echo the exact `question.prompt`. Include `option` when there is more than one preview. For a new instruction that does not answer the question, omit `answer_question`. Use the same branch and base throughout the conversation.

```json
{
  "project": "sketch-from-ink",
  "sketch": "<same sketch handle>",
  "continuation": "<previous result.continuation>",
  "option": "<selected result.options[i].id>",
  "answer_question": "<previous result.question.prompt>",
  "text": "Use 9 mm."
}
```

Inspect the option's `brief_checks`, `issues`, `ready` and, when traced, `image_check`. Use its signed `handle` with `desktop_present` or `artifact_manifest` and `artifact_read`. Resolve pending questions and obtain approval before using `change_commit` with `project`, `revision` and `preview` (the signed option handle). A changed base requires a fresh drawing.

### Bring your own agent

To run without a second language model call, use `sketch_submit` and `sketch_read`, then pass `sketch` to `agent_session_start` with the project, branch, brief and current base. The agent can inspect the PNG and use `agent_session_tool` to set independent checks with `set_brief_checks`. Call `sketch_preview` with `width_mm`, `thickness_mm` and `label` for a planar traced part in a new design. This uses the original contours and checks the STEP projection. For markup or more complex interpretations use the native revision and feature tools with `change_preview`.

Call `clarify_design` with one question after a draft exists. Record the reply with `workflow_decision` using `expected_prompt` and `answer`. Start the next session with the same sketch, updated brief and the prior option handle as `viewed`. Use `agent_session_handoff` to offer options to a new Mac conversation. The [integration test](../tests/test_sketch_chat.py) exercises this path without a signed-in model.

## What the video demonstrates

The Mac sequence uses [scripted input and window captures](../desktop/verify-sketch.swift) with live ChatGPT and a private project. Waiting time is compressed. The side-by-side rotation renders the exported STEP solids outside the Mac viewer. Both reimports measured 80 × 45 × 8 mm. Their through-holes were centered at (40, 22.5) mm and measured 6 mm and 16 mm.

The final example uses the local MCP server. The prompt supplied a width, without specifying the outline or naming the openings. The draft was 3 mm thick and the answer changed it to 9 mm. The final top projection had 99.73% intersection over union with the input mask and matched both openings. That number measures this example's two-dimensional agreement only. Model interpretations and provisional dimensions can vary.

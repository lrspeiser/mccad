# Returning to work from chat

A conversation is a way to organize work on one design. **Shared CAD** shows the same model across conversations. The version label tells you which model you are viewing. Changing tabs does not apply a revision.

When there is something different to see, use the tabs above the right pane. In **Testing**, **Test results** shows saved checks from a design session. Select a check to see its evidence, then switch back to the model without leaving the conversation. Earlier experiments can use other positions or interim models. The gap illustration explains contact. The orange band shows the measured interval where two parts first lose their required clearance. A software check alone cannot establish that a physical build works.

Open the conversation where you asked for the work. Select a result to see it on the right. A saved report opens without starting a new model call. **Show tools** opens the corresponding workspace for further work. Settings and prices in the live tools may have changed since the report.

| What you want to revisit | Where to look |
| --- | --- |
| A design or an inspector result | Use the version on the button. The inspector opens the original report tab. Viewing another version does not apply it. |
| A comparison, drawing or checkpoint | Select its inline preview or checkpoint. Saved CAD comparisons require both original signed models. |
| Goals, environment, checks, simulation, electrical, materials and costs | Choose the matching conversation or the result in the original thread. Reports use the values saved at the time. |
| A separate component proposal | Look under its parent topic. Completed component results and recent detailed work can appear as shortcuts. Older entries remain in the conversation. |
| A shop file | Use **Generated files** or **Open in Make**. Choose the timestamp, process and part you want. Opening a result never starts a machine. |
| A print layout | Reopen the plate in Make. Centered footprints are a preview. A sliced first layer is identified separately. |
| Assembly | Use **Resume step** for that CAD version. |
| Imported STEP work | Reopen that file's placement chat to see moves, placement studies and wiring. |

If the source CAD has been removed, a saved report can still be read. Older entries with no saved detail may only have a label. The original viewport camera, scroll offset, unsaved edits and temporary selections are outside the saved result. Use the copy icon on a result for its text.

## Read an assembly guide

In **Assembly**, select a numbered picture to jump to that step. The strip sits under the illustration on narrower windows. Drag the large view to rotate it. Use **Detail** to see small hardware, or select a pictured part to isolate one copy. **All parts** brings the step back. The quantity on each picture is for this step.

**In place** uses saved CAD positions. **Exploded** adds spacing for visibility. Gold arrows show alignment with the model. They don't establish a safe insertion path, tool clearance or a successful fit. Teal highlights pieces to fit when the guide identifies them. On older guides **New in view** is inferred from which copies appear together. Read the action and check before proceeding.

Use **Parts** for the full inventory. Select a part to see its 3D view, sourcing notes and the illustrated steps that use it. Choose a step to jump back. Open **Checks** for limitations. Step selection is remembered for that version and guide.

## Adding a tool

The tool registration tests check the chat profiles and desktop inventory separately. Some tools appear in both.

1. Give the tool a destination in the chat routing table. Use an existing native card, a readable result title or the context-only list in [chat_results.py](../mccad/chat_results.py). Context reads and polling do not create new conversations. Component results arrive when the design team returns its proposals.
2. For the separate desktop MCP server, check the policy in [desktop_results.py](../mccad/desktop_results.py). A result must belong to a local conversation via an explicit project and branch, native source or verified bundle. Unscoped work remains with its caller. Never select a project by foreground window. Headless calls do not add desktop activity.
3. For a new native view, add its immutable identity and destination in [PanelUpdates.swift](../desktop/Sources/PanelUpdates.swift). A result can use a saved read-only report, a verified run and inspector tab or a dedicated visual. Keep routing data separate from generated text. Do not put arbitrary URLs, scripts, credentials or binary payloads in result fields. Generic reports have a 100-field limit and shorten long fields. Use a dedicated visual for more detail.
4. Check the user path with a separate workspace through desktop MCP. Generate a result, select a different version, reopen the result, restart and try it again. Use project_chat_read with include_activity enabled to see desktop activity and cross-posts in transcript order. Use viewer_context to inspect the visible report and its run. The default transcript reader retains its original pagination.

The Python coverage checks are in [test_chat_routing.py](../tests/test_chat_routing.py). Native persistence and branch checks are in [ProjectChats.swift](../desktop/tests/ProjectChats.swift).

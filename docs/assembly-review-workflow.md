# Review an assembly from chat

Use a separate project for a new design. Start a native chat turn and keep the run ID from the returned checkpoint or option. A preview can be reviewed without applying or approving it.

## Bring in a manual

For a large PDF, start `artifact_register` with format `evidence`, the byte count and the SHA-256 of the original file. Append base64 chunks at the returned `next_offset`. To resume, submit the same size and digest again and follow the returned offset. Use `workflow_attach_registered` once when the upload is complete. The decoded reference limit is 64 MiB. See [reference search](sketch-chat.md#search-a-reference-document) for indexing and OCR limits.

Use `workflow_pdf_search` for bounded results. Preserve its page link in the answer. A PDF excerpt can have an explicit first page. The link opens the local PDF index while the citation can display the original page number. A search is source evidence. To test an engineering claim, add a measured check with a named source and an applicable pose.

## Build and review checkpoints

- Check the graph before committing expensive CAD work. Preflight catches missing part references, unused frames and graph size limits. Use `axis_angle` with a three-component axis and degrees to avoid rounding a rotation matrix.
- Use named frames and explicit occurrence roles. Unmarked occurrences default to product. The product parts list, mass and span exclude other roles. Retain fixtures and payloads that take part in collision studies. Use a fixture check with an original dimension, units and source to test the modeled gauge itself.
- Specify only the bounds that actually apply. For a span from a contact surface, name the occurrence providing the datum and the applicable study pose. Label targets separately from requirements. A superseding correction needs a reason. Earlier results keep their original checks.
- Inspect the pair history and removed occurrences when reviewing a repair. A missing part needs review even if the new version has fewer overlaps.

## Check motion on the original STEP

Use desktop MCP `project_chat_motion` with the project, branch, visible run and motion. Set a primary frame and a joint in assembly coordinates. A coupled slide can name a nested `secondary_frame` with `extra_travel_mm` relative to the primary stage. For example, with 20 mm of primary travel and 15 mm extra travel, a secondary component moves 35 mm relative to the assembly.

Default clearance applies to each pair unless a named contact can be established geometrically. Specify permitted mating surfaces and gaps only where justified. An unproven mate, a missed clearance and measured interpenetration are different findings.

- `clear` covers the specified geometry and motion. It says nothing about actuator performance, loads or real-world tolerances.
- `blocked` contains a witness. Its sample can be well inside the obstruction. When present, `pair_first_gap_loss` brackets the loss of required clearance for the reported pair in primary joint coordinates. Other pairs may have earlier problems.
- `unresolved` identifies outstanding work. Resubmit the same case with the diagnostic handle in `resume`. You may raise the query budget. Progress is reused only for completely checked pairs.

## Review assembly and share evidence

Read the pinned parts list before writing a guide. For long guides, use `read_make_parts` sizing suggestions. Submit a section of operations with `more=true`. Continue with `append=true`. Set `more=false` on the last section so the whole sequence is checked before publication. Distinguish the parts being installed from those shown only for context. Validate purchasing, hardware, access and safety independently.

Read an original artifact with `project_chat_artifact`, a run and a filename. For a local archive use `project_review_export` with explicit reference hashes and the motion run IDs associated with that preview. Use `include_chat=false` to omit the conversation. Check for private information and source excerpts before sharing. Retrieve the ZIP through `artifact_read`, extract it, open `index.html` and verify files against `sha256.json`. This offline review and a native editable project serve separate purposes.

## Transfer an unpublished local preview with its chat

For a trusted, local preview that has no committed history, a maintainer can launch the scoped stdio MCP server with `python -m desktop.transfer_preview PLAN.json` from the checkout. The plan fixes the absolute source and destination workspace paths, project, branch, selected preview run and new title. Optional studies include a motion run ID, title and note. An optional summary adds a labeled review message. The server accepts no workspace paths from the MCP client.

Keep the source idle. Run `check_transfer` and inspect its counts before installing. Close the destination app and call `transfer_preview` with confirmation, then reopen the app. Check Files, the saved conversation, the STEP digest, Simulation and the illustrated guide. The original workspace and any existing projects stay in place. On first visit the guide starts on page one. Provider session credentials and the source workspace's signing key stay behind. The next turn starts a fresh agent session with the saved chat.

Use only with workspaces you own and trust. This tool copies local conversation content, source documents, inline illustrations and project-scoped activity. It rejects conflicts and does not replace installed designs or merge branches. Use native project history export for committed projects.

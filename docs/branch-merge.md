# Combine independent CAD edits

[Review private subsystem drafts and approve a combined assembly](subsystem-review.md)

[Watch the merge replay](../examples/milestones/24-branch-merge.mp4) · [Download the merged project and checked STEP](../examples/merged-fixture.zip) · [Replay script](../examples/branch_merge.py)

Two collaborators can work from a pinned native revision, exchange .mccad files and bring their work into one project as separate branches. Outpace compares the two branch heads against their common ancestor. Independent source and metadata changes are combined. Overlapping fields return their exact paths and the values from the base, target and source.

The merged model goes through the ordinary exact preview and approval flow. Independent edits can still conflict in the assembly. The fixture demo widens both plates on one branch and moves the rear plate on another. The first combined model overlaps by 576 mm³. A corrected placement leaves an 8 mm gap. The accepted revision records both parents and reopens with that ancestry in a fresh workspace.

For a larger example, [run the ten private design sessions](blind-team.md) and compare collision checks with subsystem owners’ feedback.

## Work by branch

| Operation | MCP | HTTP |
|---|---|---|
| Inspect or create branches | `revision_branch_list`, `revision_branch` | `POST /v2/revisions/branches`, `POST /v2/revisions/branch` |
| Edit a named branch | `change_preview`, `change_commit` | `POST /v2/changes/preview`, `POST /v2/changes/commit` |
| Exchange a branch snapshot | `project_bundle`, `artifact_register`, `project_import` | [Native archive endpoints](portable-projects.md#use-mcp-or-http) |
| Preview a merge | `revision_merge_preview` | `POST /v2/revisions/merge/preview` |
| Preview older content as a new revision | `revision_restore` | `POST /v2/revisions/restore` |
| Page a branch's first-parent history | `revision_list` | `POST /v2/revisions/list` |

Use `project`, `branch`, the expected `base` and a command `key` to edit. Omitting the branch retains the previous main-branch behavior. To receive another workspace's snapshot, open the common project first, register the incoming file and supply a fresh `branch` to `project_import`. The importer verifies common ancestry before attaching the branch. Repeating an import preserves edits made afterward.

For a merge, send the target `branch`, its `base`, the `source_branch` and its expected `source_head`. A field conflict can be resolved by passing `resolutions` with exact paths and a choice of `base`, `target` or `source`. For example, `"/source/graph/features/outline/size/0": "target"` keeps the target width. Missing common ancestry or several equally recent common ancestors returns a conflict. An old merge preview expires when either branch head changes.

Apply a passing merge or restore with `change_commit`. Restoring older content creates a new revision with a reference to the selected original. History stays available, so a user can restore the previous head again. A merge revision incorporates the source head as a second parent. The first-parent history shows the target's sequence, and either parent can be reopened by exact revision ID.

## View or transfer the result

Use `desktop_present` to inspect a signed preview in the Mac viewer. When building a named branch for the Mac, pass that branch to `revision_build` to label the result and attach subsequent edits to the correct branch. The app executable accepts `--project open FILE --branch NEW_BRANCH` for an offline snapshot of a project already open in the workspace.

Linear project exports use the existing v1 format. Archives with merge or restore ancestry use v2 and retain the selected revision's reachable parents and restore references. Branch names are local to each workspace. The recipient names the branch when importing. Live synchronization, shared user roles, and persistent review comments remain roadmap work.

```sh
uv run --locked python -m examples.branch_merge out/fixture-merge
.tools/film/bin/python -m examples.film.branch_merge \
  out/fixture-merge out/fixture-merge/replay.mp4
```

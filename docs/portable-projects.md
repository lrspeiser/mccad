# Share an editable Outpace project

[Watch the handoff](../examples/milestones/23-portable-project.mp4) · [Open the example Outpace project](../examples/sensor-fixture.mccad) · [Download both STEP assemblies](../examples/sensor-fixture-deliverables.zip)

A **.mccad** file carries an accepted native revision, its ancestors and their editable source. It also carries the title, brief, requirements, named interface points and custom properties attached to each revision. Opening the file recompiles each source and checks that its normalized geometry matches the archive before it writes any revisions. The app then rebuilds the selected revision and opens its viewer.

The sensor fixture started in one workspace with two 48 mm plates, recorded a change to 54 mm, then moved to a fresh workspace. Both revision IDs and the 12 mm service-gap requirement survived. The recipient changed the width to 60 mm and exported a different STEP revision. Gmsh reopened the transferred assembly with a 21 mm gap and the edited assembly with a 15 mm gap.

## Open, save and copy

Open a native revision in Outpace and choose **Save project…**. Send the resulting file to someone with Outpace. They can use **Open CAD** to rebuild it locally. The Open CAD and Save Project menus also accept an absolute file path. If the same project name is already in use by different content, choose a new project name in the **Open as a project copy** dialog. A copy has its own revision IDs and retains a map to the originals. Import retries preserve any later local edits.

The portable file contains native source and revision records. Viewer and STEP files regenerate locally. Suppliers and imported assemblies with separate source dependencies still use their own exchange flow. Use [branches and merge review](branch-merge.md) to combine offline versions of a common project. Live synchronization and shared release evidence remain roadmap work.

## Use MCP or HTTP

| Operation | MCP | HTTP |
|---|---|---|
| Find projects and inspect a pinned head | `project_list`, `project_open` | `POST /v2/projects/list`, `POST /v2/projects/open` |
| Page history or compare two revisions | `revision_list`, `revision_diff` | `POST /v2/revisions/list`, `POST /v2/revisions/diff` |
| Create or edit source and design intent | `revision_write`, `change_preview` | `POST /v2/revisions`, `POST /v2/changes/preview` |
| Package the pinned native history | `project_bundle` | `POST /v2/projects/bundle` |
| Transfer and restore a native file | `artifact_read`, `artifact_register` with `format: "mccad"`, `project_import` | `POST /v2/artifact`, `PUT /v2/uploads/mccad/{sha256}`, `POST /v2/projects/import` |
| Copy history to a new project in the same workspace | `project_clone` | `POST /v2/projects/clone` |

Supply `metadata` on the initial native write or on a later edit pinned to the expected base. A metadata-only edit leaves the model hash unchanged. Later edits inherit metadata until the user supplies a replacement. Use `project_open` to inspect the recorded requirements. They are inputs to the design and can be compared with separately generated checks.

The portable file limit is 32 MiB compressed, 64 MiB for the revision stream and 256 revisions. The archive excludes signing keys, transcripts and workspace credentials. Import validates each revision hash and the parent chain. For newer compilers, the geometry hash must match. When compiler details change the revision IDs, the restore receipt maps source IDs to imported IDs.

## Reproduce the handoff

```sh
uv run --locked python -m examples.project_transfer out/sensor-handoff
.tools/film/bin/python -m examples.film.project_transfer \
  out/sensor-handoff out/sensor-handoff/replay.mp4
```

Use an empty demonstration directory. To test the signed app's bundled MCP service, append `--app-executable /path/to/Outpace.app/Contents/MacOS/McCAD` to the first command. The app executable also accepts `--project open FILE`, `--project open FILE --as NEW_PROJECT` and `--project save PROJECT REVISION FILE`.

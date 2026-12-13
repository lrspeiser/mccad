# Edit an imported assembly through McCAD

[STEP verification film](../examples/milestones/13-step-readback.mp4) · [Assembly editing film](../examples/milestones/14-assembly-edit.mp4) · [Mixtape work plan](mixtape-backlog.md)

Install a STEP, IGES or OpenCascade BREP file on the server. Export proprietary CAD such as an Onshape or SolidWorks design to STEP for this workflow. STEP is the preferred format for named assemblies with instance transforms. IGES and BREP can supply exchange geometry such as a replacement part or surface. The model retains exact BREP geometry for assembly edits. Native sketches, feature history, configurations, mate constraints and layouts are outside this workflow.

```sh
uv run --locked python -m mccad.imports --install "/path/to/assembly.step"
uv run --locked python -m mccad.imports --install "/path/to/replacement.brep"
uv run --locked python -m mccad.mcp
```

Use the printed source digests. Call `assembly_review` with the first digest to locate occurrences by name and path. Page through results with `offset` and `limit`, or narrow the query with `prefix`. Source IDs refer to the installed bytes. Re-exporting a CAD document creates a new source digest and may renumber its hierarchy. Resolve selections from that source before sending a new request.

| Operation | Input and behavior |
| --- | --- |
| `suppress` | Set `target` to an occurrence or group ID. Suppression removes all selected occurrences from the export. |
| `move` | Set `target` and `pose`. Rotate about `axis` and `pivot_mm` in the world frame, then apply `translation_mm`. A group move updates every descendant and the group frame. |
| `replace` | Set `target`, `donor` digest and `name`. Optionally set `select` to a donor occurrence or group. The donor anchor is aligned to the target world frame. Omitting `select` uses the entire donor with its origin as the anchor. |
| `insert` | Set `donor` digest, `name` and optional `select`, `parent` group and `pose`. Use the world frame to place the donor anchor. Omit `parent` to add the group at the assembly root. |

Submit the ordered operations through `assembly_edit`. Set either `source` for an original import or `base` for a signed edit revision. `preview` defaults to true and returns affected poses and a final nominal interference screen. Use `require_retained` when a change depends on specific mounts or other occurrences staying in the assembly. `preview: false` builds and verifies `assembly.step` and `assembly.glb`. The response includes a signed handle. Use `assembly_revision` to page the edited tree and `artifact_read` to fetch the STEP, GLB, occurrence log and verification report.

For loopback HTTP send the inner request object to `POST /v2/assembly/edit` and query a signed revision at `POST /v2/assembly/revision`. See the [OpenAPI contract](openapi.json).

Each publication is immutable. To undo an edit use an earlier revision handle or start again from the original digest. Source and donor geometry stay at their original digests. Each import runs in a fresh kernel process. Edit requests use one of two worker slots and publish a package after readback checks pass. The interference screen uses BREP intersections on changed pairs and includes overlaps that may predate the edit. Invalid or unsupported candidates are listed as unresolved. The worker reports truncation when more than 500 pairs qualify. Final-state checks exclude swept motion, fits under tolerances, and loads.

## Reproduce the non-robot fixture

```sh
uv run --locked python -m examples.assembly_edit_demo out/edit-fixture
```

The example installs a nested positioning fixture and two donors, discovers source IDs, previews the request and publishes via MCP. It removes the shipping guard, moves a three-part carriage by 22 mm, sets a wider BREP adapter into the original adapter's seat and adds a probe stop from a separate STEP. The example reads back the edited STEP and GLB through MCP. [Fixture readback evidence](../examples/assembly-edit/results/fixture-readback.json)

## Diagnose an imported STEP

The previous Mixtape report compared source bodies checked in local coordinates to STEP solids checked in installed world poses and matched by bounds. The six additional flags were attributed to STEP even though those six X44 occurrences also trigger the checker at the original poses. The writer now exports named occurrences and the verifier matches each ID after reopening the XDE hierarchy. It compares local validity and world transforms, bounds, topology counts and solid volumes. The Mixtape replay also compares placed checks before and after with the same procedure. See the [STEP findings](step-readback.md) and [fixture tests](../tests/test_assembly_edit.py).

Source defects stay visible in the reports. Group frames are recorded for new imports. Existing McCAD 0.12 caches have leaf poses and hierarchy paths, so their group frames default to identity while leaf world poses are preserved. Nested references are emitted with repeated body definitions. Finishes use sampled body colors. Disconnected surfaces survive alongside solids. The STEP verifier records a Face-to-Shell wrapper change when the same surface reopens inside a single-face shell. Curve-only selections can be exported when STEP supports the geometry and are listed as unmeshed in the GLB report.

The film uses the CAD scene and illustrative motion. It does not measure assembly sequence or fastening access.

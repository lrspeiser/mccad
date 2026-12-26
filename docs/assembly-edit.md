# Edit an imported assembly through Outpace

[Watch the file-exchange replay](../examples/milestones/19-cad-exchange.mp4) · [Download the source files, edited AP242 STEP and checks](../examples/cad-exchange.zip) · [Mixtape work plan](mixtape-backlog.md)

Import STEP, IGES or OpenCascade BREP through MCP or authenticated HTTP. STEP is preferred for named assemblies with instance transforms. Use a self-contained export of a proprietary CAD file such as an Onshape or SolidWorks design. IGES and BREP can supply an exact replacement part or surface. Native sketches, feature history, configurations and mate constraints need their native authoring formats.

## Upload and inspect

Send `artifact_register` the format (`step`, `iges` or `brep`), byte count and SHA-256. Omit `data_base64` to query the receipt. Add `offset` and a base64 chunk of up to 46,080 raw bytes to write data. Resume from `next_offset`. Repeating matching bytes is safe. The server promotes an upload after every byte is present and the checksum matches.

For a large file, stream the binary body in one authenticated request. The receipt uses the same upload store. This shell example sends a STEP file to the local HTTP service.

```sh
cad_file=/path/to/fixture.step
cad_digest=$(shasum -a 256 "$cad_file" | cut -d' ' -f1)
curl --fail-with-body --upload-file "$cad_file" \
  -H "Authorization: Bearer $MCCAD_TOKEN" \
  -H 'Content-Type: application/octet-stream' \
  "http://127.0.0.1:8765/v2/uploads/step/$cad_digest"
```

Call `cad_import` with the completed receipt's `format`, `sha256` and `size`. The response contains the source ID, declared units, signed source handle, occurrence and group IDs and validity checks. Set `expected_unit` to assert a single declared STEP or IGES length unit before publication. The engine normalizes geometry to millimetres. BREP has no declared length unit and is interpreted in mm. The original file is retained and readable by its signed handle. Uploads and artifacts are scoped to the authenticated HTTP workspace or the local stdio workspace. The default size limit is 512 MiB.

The Mac **Open CAD** picker and the local installation command are also available.

```sh
uv run --locked python -m mccad.imports --install "/path/to/assembly.step"
uv run --locked python -m mccad.imports --install "/path/to/replacement.brep"
uv run --locked python -m mccad.mcp
```

Call `assembly_review` with the printed source digest to locate occurrences by name and path. Page through results with `offset` and `limit`, or narrow the query with `prefix`. Source IDs refer to the installed bytes. Re-exporting a CAD document creates a new source digest and may renumber its hierarchy. Resolve selections from that source before sending a new request.

## Edit and export

| Operation | Input and behavior |
| --- | --- |
| `suppress` | Set `target` to an occurrence or group ID. Suppression removes all selected occurrences from the export. |
| `move` | Set `target` and `pose`. Rotate about `axis` and `pivot_mm` in the world frame, then apply `translation_mm`. A group move updates every descendant and the group frame. |
| `replace` | Set `target`, `donor` digest and `name`. Optionally set `select` to a donor occurrence or group. The donor anchor is aligned to the target world frame. Omitting `select` uses the entire donor with its origin as the anchor. |
| `insert` | Set `donor` digest, `name` and optional `select`, `parent` group and `pose`. Use the world frame to place the donor anchor. Omit `parent` to add the group at the assembly root. |

Submit the ordered operations through `assembly_edit`. Set either `source` for an original import or `base` for a signed edit revision. `preview` defaults to true and returns affected poses and a final nominal interference screen. Use `require_retained` when a change depends on specific mounts or other occurrences staying in the assembly. `preview: false` builds and verifies `assembly.step` and `assembly.glb`. The response includes a signed handle. Use `assembly_revision` to page the edited tree and `artifact_read` to fetch the STEP, GLB, occurrence log and verification report.

Use `cad_export` with an installed `source` or signed edited `base` to produce an AP242 assembly and GLB. Set `profile: "ap214"` for AP214 IS. Each export checks its geometry through STEP readback. Call `cad_validate_exchange` with the export handle for a fresh pass through the STEP reader, comparing names, transforms, validity, volume, bounds and topology counts. Use `revision_build` for files from a native Outpace feature graph. [OCCT STEP translation profiles](https://occt3d.com/dev/doc/overview/html/occt_user_guides__step.html#occt_step_4_2_2)

| MCP | HTTP |
|---|---|
| `artifact_register` | `POST /v2/artifacts/register` |
| `cad_import` | `POST /v2/cad/import` |
| `assembly_edit` | `POST /v2/assembly/edit` |
| `assembly_revision` | `POST /v2/assembly/revision` |
| `cad_export` | `POST /v2/cad/export` |
| `cad_heal` | `POST /v2/cad/heal` |
| `cad_validate_exchange` | `POST /v2/cad/validate` |

For loopback HTTP send the inner request object. See the [OpenAPI contract](openapi.json).

Each publication is immutable. To undo an edit use an earlier revision handle or start again from the original digest. Source and donor geometry stay at their original digests. Each import runs in a fresh kernel process. Edit requests use one of two worker slots and publish a package after readback checks pass. The interference screen uses BREP intersections on changed pairs and includes overlaps that may predate the edit. Invalid or unsupported candidates are listed as unresolved. The worker reports truncation when more than 500 pairs qualify. Final-state checks exclude swept motion, fits under tolerances, and loads.

## Reproduce the non-robot fixture

```sh
uv run --locked python -m examples.assembly_edit_demo out/edit-fixture
```

The example uploads a nested inch-based STEP positioning fixture, a BREP adapter and a STEP probe stop. It removes the shipping guard, moves a three-part carriage by 22 mm, sets the wider adapter into its original seat and adds the stop. The edited assembly exports as AP242 and the fresh readback confirms ten solids and no new validity failures. A separate Gmsh application readback agrees on the solid count and total volume. The archive includes both reports, the source checksum and the edit tree's occurrence IDs.

## Diagnose an imported STEP

The previous Mixtape report compared source bodies checked in local coordinates to STEP solids checked in installed world poses and matched by bounds. The six additional flags were attributed to STEP even though those six X44 occurrences also trigger the checker at the original poses. The writer now exports named occurrences and the verifier matches each ID after reopening the XDE hierarchy. It compares local validity and world transforms, bounds, topology counts and solid volumes. The Mixtape replay also compares placed checks before and after with the same procedure. See the [STEP findings](step-readback.md) and [fixture tests](../tests/test_assembly_edit.py).

Source defects stay visible in the reports. Group frames are recorded for new imports. Existing Outpace 0.12 caches have leaf poses and hierarchy paths, so their group frames default to identity while leaf world poses are preserved. Nested references are emitted with repeated body definitions. Finishes use sampled body colors. Disconnected surfaces survive alongside solids. The STEP verifier records a Face-to-Shell wrapper change when the same surface reopens inside a single-face shell. Curve-only selections can be exported when STEP supports the geometry and are listed as unmeshed in the GLB report.

Use [CAD healing](cad-healing.md) when a specific occurrence has a repairable solid or a surface skin with a small seam. The repair report measures the change and preserves the original source for comparison.

The film uses the CAD scene and illustrative motion. It does not measure assembly sequence or fastening access.

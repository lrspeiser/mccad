# Start a CAD project from an empty workspace

An agent can create a blank native project, record its design intent, stage a requirements change, and add the first exact solids through the same revision workflow used for later edits.

[Watch the model-backed fixture replay](../examples/milestones/40-project-setup.mp4) · [Download both STEP files and the editable project](../examples/project-setup-fixture.zip)

## Workflow

1. Call `workspace_capabilities` with `{}`. The result lists tools and their effects for the current connector, model and display units, exchange imports and compiler availability. The team connector returns the authenticated project and role.
2. Call `project_create` with a project slug, idempotency key and optional `metadata`. The root revision has zero features, parts and occurrences. Repeat the same request to retrieve the same revision. Use `project_open` or `requirements_read` to get the accepted intent.
3. Call `requirements_update` with the project, branch, pinned base and a new key. Use `set` to add or replace entries by ID and `remove` to delete entries. A numeric requirement has a comparator and a unit-bearing target. Equality can have a symmetric tolerance in the target's unit. Mark an entry `required` or `preferred` when needed.
4. Call `project_configure` the same way to stage settings. The request updates supplied fields and carries other intent forward. A supplied map replaces that entire map. It can hold custom properties, dimensional parameters or interfaces. A named interface frame must exist in the pinned model. Display units can be millimetres or inches. Model geometry is stored in millimetres in the right-handed world frame.
5. Review the returned metadata and call `change_commit` with the signed handle, project and proposed revision. A move of the branch head invalidates an outstanding preview. `requirements_read` can still retrieve the requirements as accepted at an earlier revision.
6. Use `change_preview` with a typed `source` and the accepted base to add the first geometry. The feature and assembly commands work on the resulting native project. Use `revision_build` for checked STEP and viewer geometry, and `project_bundle` to save the entire history. A build of a blank revision yields a signed source and plan with an `empty` status. The viewport becomes available when the project has geometry.

The same operations are available at `POST /v2/workspace/capabilities`, `/v2/projects/create`, `/v2/projects/configure`, `/v2/requirements/read` and `/v2/requirements/update`. See the [HTTP contract](openapi.json) and [portable project format](portable-projects.md).

Named parameters are stored with the project. Binding them to sketch dimensions, named configuration variants and automatic requirement-to-test linkage remain open. For the fixture, the replay evaluates the recorded service gap against a direct measurement of both re-opened STEP solids.

## Replay

```bash
uv run python -m examples.project_setup --output /tmp/mccad-project-setup
```

Pass `--app /Applications/McCAD.app/Contents/MacOS/McCAD` to use the bundled engine. The replay sets an 8 mm minimum service gap and approves a revision to 12 mm while the project is blank. It builds two 66 mm wide plates and measures a 9 mm gap. After a typed edit makes both plates 60 mm wide, STEP readback verifies two valid solids with 15 mm between them. The final `.mccad` archive retains all four revisions, including the blank origin.

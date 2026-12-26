# The system Outpace should become

**Design premise.** An agent says what must fit, survive and cost what. It can propose competing structures, request evidence, patch a design and retrieve manufacturing files without operating a viewport. Embed the algorithms in deterministic services. Let agents choose strategies and interrogate failures. The [implemented revision service](revisions.md) and [carrier study](demo.md) cover a subset. Everything below is a target contract. Use the [OpenAPI file](openapi.json) for current routes.

```mermaid
flowchart TD
    A[Agents and pipelines] --> B[HTTP and MCP adapters]
    B --> C[Validate intent, budgets and permissions]
    C --> D[(Immutable design revisions)]
    D --> E[Study coordinator]
    F[Approved part snapshots] --> D
    E --> G[Batch screens on CPU or GPU]
    G --> H[OCCT solids and KiCad compilation]
    H --> I[Mesh, circuit and motion workers]
    I --> J[Evidence and failure records]
    J --> K{Budget and objectives met?}
    K -- Explore --> E
    K -- Stop --> L[Rank feasible alternatives]
    L --> M[Rebuild, verify and package]
    M --> N[(Content-addressed artifacts)]
    N --> B
```

## 1. One source of design intent

Store an immutable, typed intermediate representation (IR) per revision. A revision binds an authored source graph, external file digests, catalog lock, parent revisions and migrations. Preserve original uploads byte for byte under their access policy. A STEP export cannot recover a sketch constraint or circuit intent. An imported solid starts as a frozen body with declared interfaces. Recognition can propose editable features only after checking the regenerated model.

| Entity | Identity, fields and invariants |
|---|---|
| Project, revision, patch | Tenant-scoped UUIDs, parent hash, author, schema, generator version and base precondition. A patch is a typed operation list applied atomically. Fork on concurrent conflicts. |
| Requirement | Stable ID, measurable quantity, upper/lower bounds, units, cases, uncertainty, evidence threshold, hard or objective. Never relax a hard constraint implicitly. |
| Parameter and feature | Typed value, interval or enum, unit, expression AST, named inputs, outputs, tolerance and dependency edges. Restricted pure arithmetic. No arbitrary scripting. |
| Part definition and occurrence | One feature tree or imported source, many rigid transforms. Instance IDs distinguish two identical bolts. Keep right-handed frames, material assignment, BOM count and suppression state. |
| Interface | Named planes, axes, seats, connectors, ports, net classes, hole patterns, keep-outs, access paths, thermal contacts and collision proxies. Distinguish a mechanical mate from an electrical or thermal connection. |
| Circuit and board | Hierarchical block, component UUID, symbol revision, pin map, footprint, port type, net, rail, stackup, placement, routing, model, losses and 3D transform. Reference designators are display names. |
| Study and case | Revision, allowed substitutions, topology grammar, loads, restraints, environmental corners, solver settings, seed, objective ordering, budgets and stop conditions. |
| Evidence | Exact candidate and case digests, method/fidelity, input/output hashes, rule versions, numerical error, diagnostics, status and domain of validity. Inherit only when input closure is identical. |

Use SI quantities internally with explicit dimensions and angular conventions. Accept structured values like `{"value":"2.54","unit":"mm"}`. Normalize decimals and frame transforms before hashing. OCCT workers use mm, structural decks may use N/mm/MPa and circuit adapters use V/A/s. A typed conversion table and reference fixtures check every boundary. Include temperature offsets and distinguish mass in kg from weight in N. The pilot uses unit-suffixed fields and a single coordinate convention.

**Example target patch** for moving both a bulkhead opening and the board connector that must mate with it. These operations illustrate a future revision API.

```json
{
  "base": "rev_41",
  "operations": [
    {"op":"parameter.set","id":"port_offset","value":{"value":"18","unit":"mm"}},
    {"op":"mate.align","from":"pcb.J1.insert_axis","to":"wall.port.axis"},
    {"op":"rule.require","quantity":"cable.bend_clearance","min":{"value":"4","unit":"mm"}}
  ],
  "regenerate": ["geometry","board","interference","derived_cases"]
}
```

A failed edit returns the smallest useful conflict set, involved entities, residuals and possible repairs. The parent remains usable. A successful edit invalidates the wall cut, connector placement, affected traces, clearance tests, drawings, meshes and dependent evidence. A resistor value change with the same package can reuse geometry but invalidates circuit results, price and heat loads.

## 2. Geometry compiler

1. Parse and validate dimensions, bounds and allowed operations. Sort acyclic feature dependencies. Collapse coupled sketch or mate constraints into local equation systems. Detect unanchored degrees of freedom, incompatible units, cycles and mirrored transforms early.
2. Solve sketches in their owning plane. Anchor a datum. Solve scaled residuals using a rank-revealing Jacobian and damped steps, seeded by the previous branch. Report remaining freedom and contradictory constraints. Represent an intended slide explicitly. Avoid solver-dependent flips on edits.
3. Lower primitives, constrained profiles, extrude, revolve, sweep, loft, pattern, boolean, holes, shell and dress-up features in stages. Start with analytic shapes. Apply expensive fillets late. Maintain tolerances per operation and preserve before/after shapes when a kernel fails. Add sheet-metal rules for bend radius, K-factor, relief and unfold validation separately.
4. Give references semantic identity such as `base.holes[fixture_A].wall`. Propagate kernel generated, modified and deleted history through every feature. Resolve against surface type, parent feature, local frame, adjacency and dimensional intervals. A split may produce a named set of faces. Ambiguity, missing faces or inconsistent area fails closed with `REFERENCE_AMBIGUOUS`. Never silently select face 17 after a recompute.
5. Insert occurrences by frame, solve mates, check mechanism rank and limit motion. Acceleration structures prune obviously disjoint pairs. Test surviving pairs with B-rep distance or intersection, and sweep through insertion and maintenance paths. Separate allowed contact, clearance and interference. Model tool approach and harness slack.
6. Validate solid count, closures, orientation, volume, self-intersections, minimum walls and bounding boxes. Sewing and healing must record changes and stay within project tolerances. Recompute mass and interfaces after healing. Export with occurrence names and units, then re-import into a clean process and compare analytic invariants and metadata.

## 3. Agent boundary

Implement one application layer. Generate HTTP/OpenAPI and MCP input/output schemas from the same versioned definitions. Stdio for local tools, authenticated Streamable HTTP for remote clients. Follow the MCP [tool contract](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) and [transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports). Negotiate protocol versions independently of IR versions. Large binaries become permission-checked resources with content type, size and digest. Return compact summaries, pagination and evidence links.

| Proposed HTTP operation | MCP tool | Semantics |
|---|---|---|
| `POST /v2/imports` | `asset_import` | File handle and hash, expected format, optional unit override. Quarantine first. Return diagnostics and unbound inputs. |
| `POST /v2/revisions` | `revision_create` | Commit validated source or base plus typed patch. Return revision, dirty set and conflicts. |
| `POST /v2/queries` | `geometry_query` | Select by semantic ID, measure distance, inspect a section, report contacts, constraints, mass breakdown and unresolved references. |
| `POST /v2/parts/resolve` | `parts_resolve` | Filter permitted inventory, check compatibility, freeze allowed snapshots. No implicit subscription or purchase. |
| `POST /v2/studies` | `study_start` | Submit objectives, cases, alternatives and budget. Return job ID immediately. |
| `GET /v2/jobs/{id}` | `job_read` | Counts, cost, progress, warnings, next cursor. Support resumable event streams. |
| `POST /v2/jobs/{id}/cancel` | `job_cancel` | Stop new leases, checkpoint cooperative tasks, retire stragglers. Preserve prior evidence. |
| `POST /v2/simulations` | `simulation_run` | Revision or uploaded file plus compatible case and model lock. Reject missing physics. |
| `GET /v2/studies/{id}/front` | `study_compare` | Constraint violations, uncertainty, dominance, family breakdown and links to traces. |
| `POST /v2/packages` | `package_build` | Rebuild one revision using a named delivery profile. Distinguish exploratory, verified and release-eligible. |
| `GET /v2/artifacts/{sha}` | `artifact_read` | Check tenancy and vendor rights before serving bytes or a short-lived capability. |

Return stable errors with `code`, `entity_ids`, `actual`, `expected`, `units`, `retryable` and `evidence_uri`. For example, a failed imported case reports an unbound clamp and two candidate planes with areas. The agent can issue a binding patch without looking at a screenshot. Support read-only previews as static exports only. No desktop, browser canvas, interactive editor, macros or visual automation in the control path.

## 4. Execution and persistence

- **PostgreSQL** holds immutable revisions, feature dependencies, study and trial rows, leases, an event outbox, catalog permissions and budget reservations. A private object store holds content-addressed source files, B-reps, solver inputs, fields, reports and releases. Keep large arrays outside SQL. Never deduplicate across incompatible tenant permissions.
- **Request idempotence** uses tenant, operation and caller key. Same key with a different request hash returns conflict. A stage cache key includes normalized inputs, dependencies, tolerances, physical model and solver versions, precision policy, seed and image digest. Changing stock price invalidates cost rankings independently of structural runs.
- **Lifecycle** runs queued → leased → running → succeeded, failed, cancelled or needs input. Use bounded heartbeats and renewable leases. Atomically publish one manifest per stage with a fencing token. A timed-out worker cannot overwrite a replacement. Retry transient node failures, quarantine reproducible crashes, record invalid geometry and solver divergence separately from physical infeasibility.
- **Workers** declare CPU cores, RAM, scratch, GPU type and memory, license slots and supported versions. A work item names approved operations, immutable handles and a resource cap. Run untrusted importers and solvers in disposable sandboxes without ambient credentials, outbound network or host mounts. Cap decompressed bytes, faces, mesh elements, process count, duration and output. Treat catalog descriptions, CAD attributes, SPICE directives and uploaded text as untrusted data.
- **Authority** separates author, proposer, evaluator and releaser. Agents request edits within scope. Evaluators own constraints and evidence. Neither a solver nor a proposer can grant itself supplier access, change acceptance criteria or approve manufacturing. Log every mutation and entitlement check.

## 5. Exchange and delivery matrix

| Domain | Pilot emits | Production delivery and acceptance |
|---|---|---|
| Editable source | Study and selected parameters in JSON | Versioned graph, dependency lock, external references, migrations and reproducible replay. Rebuild after a dimensional edit. |
| Mechanical | OCCT BREP, carrier and two-solid assembly STEP, STL, section DXF | STEP AP242 with tested assembly structure and supported PMI, IGES for legacy surfaces, STL and 3MF meshes, glTF preview. Compare volume, names, tolerances, transforms, handedness, colors and mesh closure independently. |
| Drawings and manufacturing | Section only | Dimensioned part and assembly PDF/SVG/DXF, datums, GD&T, finish, tolerances, bend tables, flat patterns and BOM balloons. Check every dimension against its source feature. Toolpaths require a separate machine, tool and postprocessor qualification. |
| Vendor-native files | None | Test FCStd through a FreeCAD worker. For SLDPRT/SLDASM, CATPart, IPT, DWG, XT or others, acquire an appropriate API or translator with unattended rights. Declare read, write, feature editability, version and fidelity separately. Fail unsupported requests with available alternatives. |
| Electrical | Example KiCad PCB, BOM CSV and SPICE | KiCad project, schematic and board, locked libraries, netlist, centroid positions, Gerbers, drills, stackup, IPC-2581 where qualified, assembly PDF and populated STEP. Re-open and verify net parity and manufacturing rules. |
| Analysis | STEP-bound case, beam screen, optional FEA and DC results | Mesh and named sets, CalculiX input, SPICE decks, MJCF/URDF, VTU fields, traces, convergence reports and cross-domain tolerances. Validate every deck in its intended solver. |

A format is supported only for the specific profiles it passes. Report imported dumb solids, reconstructed features, missing PMI and unsupported native history explicitly. A file extension is never sufficient evidence.

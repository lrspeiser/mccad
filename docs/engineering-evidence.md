# Engineering evidence for a CAD revision

An agent can add a signed evidence record to an exact native revision or checked STEP assembly. Reviewers can trace that record from the shop packet to the approval and published ZIP, including the original report and its checked file hashes.

[Watch the fixture evidence replay](../examples/milestones/42-engineering-evidence.mp4) · [Download the fixture review packet](../examples/fixture-evidence-release.zip)

## Record and inspect evidence

1. Choose an accepted native revision with its project and branch, or a checked exchange handle. Select assembly, part or occurrence scope. Assembly is the default. Structural evidence covers its inspected occurrence. Motion evidence covers the tracks and pairs in the signed case.
2. Use `evidence_add` with the source, scope, title and typed record. Use `artifact_register` with format `evidence` for CSV, JSON, PDF or plain text attachments. Supply the raw byte count and SHA-256. The registration limit is 64 MiB. Individual evidence tools may impose tighter limits.
3. Use `evidence_read` with the resulting handle. It returns the exact CAD pin, scope, evidence selector, submitter, assessment, and checked file inventory. Use `artifact_read` to retrieve the files.

| Record | Source and check |
| --- | --- |
| `inspection` | Select a signed drawing, sheet and axis. Outpace retrieves that exact STEP span result and retains the drawing and report. Native drawings use a part scope for part sheets. Imported STEP part sheets use occurrence scope. |
| `physical_measurement` | Supply the specimen, observation date, operator, instrument, calibration, procedure, reading, uncertainty basis and raw file. Select the named quantitative requirement on the native revision to compare its limits with the full reported uncertainty interval. A crossing interval is indeterminate. A synthetic reading stays contextual. |
| `vendor` | Supply a supplier ID, SKU, document type, issuer, reference, date and source copy. A packet checks the SKU against its purchasing lines and the selected part when scoped. A reviewer confirms provenance, applicability and currency. |
| `simulation` | Select a signed structural or native motion result. Outpace carries the case hash, inputs, results and associated field or witness files. The reported numerical status and validation scope travel with those files. |

The physical measurement rule is a conservative interval test for this workflow. Reviewers still check the declared calibration and uncertainty assumptions against the raw attachment. [NIST on decision rules and measurement uncertainty](https://www.nist.gov/publications/assessment-conformity-decision-rules-and-risk-analysis)

## Put evidence in a release claim

Supply the evidence handles as `evidence_records` in `fabrication_packet`. Add `required_records` entries with a claim ID, scope, and the exact selector from each required record. A required inspection must be based on the drawing attached to that packet. For simulation, the selector includes the signed case SHA-256. For physical measurement, select the native requirement ID.

`release_preflight` reports which records satisfy each claim. Missing, failed and indeterminate evidence block a required claim. Records submitted as physical observations or vendor documents need a reviewer justification. The approval challenge includes an evidence set digest and the full packet manifest. The released ZIP carries the verified evidence files. Pass a packet, preflight or published release handle to `evidence_read` to review its claim list, with an optional record ID for the full record.

The Mac **Delivery** inspector lists the claim dispositions and reveals each hash-checked record. The API equivalents are `POST /v2/evidence/add` and `POST /v2/evidence/read`.

## Replay the example

```bash
uv run --extra fea python -m examples.engineering_evidence_demo /tmp/mccad-evidence
```

The replay checks a 6 mm fixture plate on STEP readback and solves a 10 N load case on two meshes. The synthetic gauge data stays attached, and preflight blocks the packet that requires a physical measurement. A separate signed packet covers documentation review using the STEP and simulation claims, and retains the synthetic record as context.

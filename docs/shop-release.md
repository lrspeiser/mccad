# Shop review packets

Outpace freezes the files and approvals for a single accepted native revision into a local shop-review ZIP. The mill and router profiles cover review of geometry and documentation. Machine setup, toolpath verification, lathe handoff and production authorization are separate roadmap work.

[Watch the fixture replay](../examples/milestones/32-shop-release.mp4) · [Download the signed demonstration packet](../examples/optical-fixture-shop-release.zip)

## Build and review a packet

| Step | MCP | HTTP |
| --- | --- | --- |
| Collect checked CAD and documentation | `fabrication_packet` | `POST /v2/release/packet` |
| Inspect blockers and request a signature | `release_preflight` | `POST /v2/release/preflight` |
| Record a scoped approval | `release_authorize` | `POST /v2/release/authorize` |
| Publish the immutable local ZIP | `release_publish` | `POST /v2/release/publish` |
| Inspect the hashes and retrieve the files | `artifact_manifest`, `artifact_read` | `POST /v2/artifacts/manifest`, `POST /v2/artifact` |

Generate a drawing bundle and BOM for the same `source` project, branch and accepted revision. Give the packet both signed handles and the profile `mill_review` or `router_review`. Include an assembly sheet and X, Y and Z span checks for every manufactured part. Router parts also need a checked XY section DXF. Section DXFs are geometry references for review. Specify stock blanks and their process in the BOM. The packet can require a `structural`, `fasteners` or `motion` result from the same revision. The approved scope is limited to the exact cases in those reports.

The packet collects assembly and part STEP, GLB, PDF, the native `.mccad` project, check reports, section DXFs, the BOM, buy and stock worksheets and an inspection CSV. In the CSV, the design nominal and CAD readback sit beside blank fields for the physical reading, instrument and measurement uncertainty. The manifest records file lengths, hashes, units and coordinate frames. In the Mac **Delivery** inspector, open the drawing or click a check to highlight its affected part.

The fixture demo blocks a 5 mm base against a 6.00 ± 0.05 mm drawing requirement. Outpace rebuilds the base to 6 mm, adjusts the two riser placements and reruns drawing and BOM checks. The released example uses a disposable reviewer key. Supplier availability and lead time stay listed for confirmation.

## Review authorization

A workspace administrator records trusted reviewer public keys in `release-reviewers.json` at the workspace root. Each entry carries an ID, a raw 32-byte Ed25519 public key encoded in hexadecimal, the permitted projects and the permitted profiles. The Outpace process needs access to this file. The reviewer keeps the private key in their signing environment, which can be separate from the CAD workspace. The reviewer identity and product scope are independent of the Mac app's Developer ID signature. [Ed25519 signing and verification documentation](https://cryptography.io/en/41.0.6/hazmat/primitives/asymmetric/ed25519/)

Preflight returns `eligible`, blocking issues, evidence coverage and a `challenge`. Resolve blockers and repeat the packet run. For each `required_exceptions` entry, write a justification with the same `id` and `target` and a `note`. These acknowledgements cover purchasing uncertainty and submitted engineering records for documentation review. Blocking geometry, dimension, sourcing-assignment and engineering issues require a corrected packet.

Use [engineering evidence](engineering-evidence.md) to attach signed inspection reports, recorded measurements, supplier documents and solver results. Preflight binds the declared evidence claims and record hashes to the approval challenge, and the ZIP contains the underlying evidence files.

Sign the bytes from `mccad.release.approval_message(challenge, reviewer, exceptions)`. The signed message is ASCII JSON with sorted keys and compact separators. Pass the resulting hexadecimal signature, the reviewer ID, the same ordered exception objects and the signed preflight handle to `release_authorize`. Pass the resulting approval handle to `release_publish`. The server verifies the current reviewer scope again, checks the packet bytes, and returns the same release for a retry with the same approval. CAD Chat exposes packet preparation and preflight. Signature creation stays with the reviewer.

The ZIP carries the exact packet manifest, preflight and approval receipts and the released files. To verify it elsewhere, recompute the SHA-256 of `packet-manifest.json` and compare it with the signed challenge, check every file against that manifest, and verify the approval using the reviewer's public key from your own trust registry. Verify the scope and acknowledgements before relying on that approval.

Run `python -m examples.shop_release /path/to/empty-workspace` to reproduce the demo. Add `--app-executable /Applications/Outpace.app/Contents/MacOS/McCAD` to use the bundled engine. The example writes a temporary public-key registry and uses an in-memory signing key for its demonstration workspace.

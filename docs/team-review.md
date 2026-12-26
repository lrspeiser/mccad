# Private team review

[Review private subsystem drafts and approve a combined assembly](subsystem-review.md)

A project owner can invite viewers, editors and release approvers to an Outpace server. Each member connects through MCP or HTTPS with their own credential. The Mac pilot can download a portable native project from the team server and open it offline. Local projects continue to use the existing local MCP path.

[Watch the 27-second fixture review](../examples/milestones/36-team-review.mp4) · [Download STEP, the editable fixture and audit evidence](../examples/team-review-fixture.zip)

| Role | What the member can do |
|---|---|
| Viewer | Open pinned revisions, inspect geometry and review comments, download signed files, and check out a native project. |
| Editor | Preview and apply checked CAD revisions, branch and merge, add or resolve review comments, and generate evidence and shop packets. |
| Release approver | Read and comment on the model, preflight packets, and sign and publish a packet with their configured reviewer key. |
| Administrator | Manage membership and read the audit log. Administrators can also edit. Shop authorization requires an approver account and the matching Ed25519 key. |

Each team credential is scoped to one project. The server records invitation, redemption, revocation, review, revision conflict, file and authorization events under that project. The audit omits credential values and comment text. A revocation blocks subsequent requests using that credential. A member retains files they already checked out.

## Carry review comments through changes

Call `review_comment` with `{"review":{"action":"list","revision":"<sha256>","include_ancestors":true}}` over the team connector. The response includes both merge parents. Each comment retains its original revision and author. An anchor is marked `unchanged`, `changed` or `missing` using its feature or occurrence fingerprint. Project-level comments use `project`. With the flag omitted, only the requested revision appears.

If two branches modify one named cutting tool, Outpace treats its location and dimensions as one choice. In `revision_merge_preview`, select the whole tool at the returned path and recheck the resulting geometry. Applying the merge requires the same two pinned branch heads.

## Host the service

Bootstrap an administrator on the server in a private workspace. Names in this example use `sensor-fixture` for the project and `owner` for the administrator.

```sh
export MCCAD_OUT="$PWD/private-team-workspace"
uv run python -m mccad.team bootstrap sensor-fixture owner --token-file "$PWD/mccad-owner.token"
MCCAD_TEAM=1 uv run python -m mccad.http
```

That service listens only on loopback. For a private network use `MCCAD_TEAM_BIND`, `MCCAD_TEAM_PORT`, `MCCAD_TEAM_CERT` and `MCCAD_TEAM_KEY`. The server requires a certificate and key for a non-loopback bind. The connector verifies the origin and uses the connector’s default certificate trust bundle. For a private certificate authority, supply its certificate with `MCCAD_TEAM_CA_FILE`. Use a host name that the certificate covers. The transport uses the Authorization header for bearer credentials. [Bearer token transport](https://www.rfc-editor.org/rfc/rfc6750) · [Uvicorn HTTPS settings](https://uvicorn.dev/settings/#https)

Team mode uses a separate project store under `$MCCAD_OUT/.team`. To migrate a local design, export a portable project and import it through an editor connection. Set the import’s `project` field to the team project slug. An existing local or static-token workspace remains in its original location.

## Connect a collaborator

1. The administrator calls `project_access_update` with `{"change":{"action":"invite","member":"alex","role":"editor"}}`. The one-time invitation lasts one hour. The term of the resulting member credential defaults to seven days and can be set in the invite.
2. The recipient puts the invitation value in an owner-only file, sets `MCCAD_TEAM_INVITE_FILE` to that path, and sets `MCCAD_TEAM_TOKEN_FILE` to a new file for their credential. Set `MCCAD_TEAM_URL` to the service origin. Run `uv run python -m mccad.team_client --redeem` or the signed Mac executable with `--team-mcp --redeem`.
3. In the MCP client, use the command below. Set `MCCAD_TEAM_CA_FILE` in the environment only when using a private CA.

```json
{
  "mcpServers": {
    "mccad-team": {
      "command": "/Applications/Outpace.app/Contents/MacOS/McCAD",
      "args": ["--team-mcp"],
      "env": {
        "MCCAD_TEAM_URL": "https://cad.example.net:8765",
        "MCCAD_TEAM_TOKEN_FILE": "/Users/alex/.config/mccad/team.token"
      }
    }
  }
}
```

For a source installation, use the existing Python environment and run `python -m mccad.team_client`. Use `team_session` to confirm which project and role the client opened. `project_members` shows current and expired grants, pending invites and revocations. To revoke an invite or a member, call the same access tool with `{"change":{"action":"revoke","member":"alex"}}`.

## Review a real revision

1. Open the desired revision with `project_open` or inspect it with `model_tree` and `assembly_tree`.
2. An editor or approver can call `review_comment` with a revision and a named feature or occurrence. For example, use `{"review":{"action":"add","revision":"<revision>","anchor":{"kind":"occurrence","id":"front"},"body":"Keep the service gap while widening the plate."}}`. Use `action: "list"` to inspect discussion on that revision and `action: "resolve"` with the comment ID to record disposition.
3. Apply a signed, clash-free preview using the existing `change_preview` and `change_commit` tools. A concurrent edit from an older base returns a conflict. Use the current head and a fresh preview to revisit the change.
4. Call `team_checkout` on a pinned revision to download and verify the portable archive. Open the returned file in Outpace. It includes the native CAD and history. Discussion and audit records stay with the team service.
5. Release preflight can be run by an editor or approver. Configure the approver’s public key in that project’s `release-reviewers.json` as described in the [shop approval workflow](shop-release.md). The authenticated member must match the signature identity and the approved packet’s reviewer.

## Reproduce the milestone

```sh
uv run python -m examples.team_review --output /tmp/mccad-team-replay
```

The replay starts a loopback HTTPS server with a temporary test certificate and connects independent MCP clients. It builds a two-plate fixture, pins a comment to the front plate, rejects solid overlap at 82 mm, applies the 60 mm design, and rejects a second editor’s stale change. The accepted STEP reopens with two valid solids and 15 mm between the plates. Two clients download identical native archives. A revoked viewer loses service access and the downloaded archive still rebuilds offline.

The pilot uses per-project access credentials and a single host for storage and execution. A second-physical-Mac run, read-only browser links, native team comments, service backup and restore, and managed identity and retention remain release work.

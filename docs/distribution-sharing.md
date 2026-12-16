# Local projects, app downloads and sharing

## What ships in Outpace 0.19.32

The Mac app runs locally. It starts the viewer, chat interface, desktop MCP and local API without downloading the entire CAD toolchain. A feature can need more than one library. For example, a simulation can use geometry and physics. Open **••• → Engineering Libraries** to download ahead of a trip. Online chat services, fetching new catalog data and app updates still need their respective connections. You can use the current [portable project format](portable-projects.md) and [branch workflow](branch-merge.md) for handoffs.

Each release pins an exact set of Apple silicon libraries. The signed app contains a manifest with the archive sizes and SHA-256 hashes, allowed paths, file sizes and per-file checksums. The loader fetches from a fixed HTTPS GitHub release, checks contents in a temporary directory, then renames into place. Processes coordinate through a per-library file lock. Subsequent processes verify installed files before using them. A failed download leaves the feature unavailable until retry. A different release can reuse identical archives. Different versions can occupy additional disk space.

| Library | Compressed MiB | Example use |
| --- | ---: | --- |
| CAD geometry | 212.0 | CAD solids, STEP exchange and assembly constraints |
| Apple GPU | 44.2 | MLX acceleration |
| Computer vision | 44.0 | OpenCV image and motion analysis |
| Finite element meshing | 29.2 | Gmsh |
| Numerical analysis | 19.8 | SciPy solvers |
| Physics simulation | 18.7 | MuJoCo |
| All six together | 367.9 | Downloaded once per cache for these versions |

The default cache lives in `~/Library/Application Support/McCAD/Components`. It is separate from project data. Empty Trash keeps this cache. Downloading every library brings disk usage close to the previous full installation. The primary savings come from leaving unused libraries off the Mac and reusing identical archives. Some spline helpers run in Python because the optional Numba compiler uses executable memory that the hardened runtime rejects.

Desktop MCP exposes `viewer_libraries` with `{"request":{}}` to list sizes and cache state, or `{"request":{"install":"geometry"}}` to prefetch by ID. For HTTP POST to `/v2/viewer/libraries` with the inner object. Only the six pinned names are accepted. A cached entry indicates presence on disk. The loader checks integrity at use. See [Files and Trash](design-studio.md#start-fresh-and-restore-projects) for the separate project lifecycle.

### Publishing a Mac build

Use a fresh release tag and an unused output directory. Set `MCCAD_COMPONENT_TAG` for `desktop/build-mac.sh` to package the libraries after native code signing and before sealing the outer app. Without that variable, the build is self-contained. A rebuild can produce different hashes because signing timestamps are part of the native libraries. Keep the original assets available for older installed apps.

1. Compare the generated archives with the signed app's `Contents/Resources/Engine/components.json`. Include the dependency license and distribution metadata in the app.
2. Upload the ZIPs as assets of a GitHub release in this repository using the exact tag in the manifest. Verify each asset digest. Publish the library release before publishing the app. Never replace existing assets.
3. In isolated `MCCAD_OUT`, `MCCAD_STUDIO_DIR` and `OUTPACE_COMPONENT_CACHE` directories, start MCP, run a STEP round trip and exercise each optional library. Repeat offline with the same cache. Run the app's `--engine-check` and `--viewer-check`, then the Mac workspace test. Notarize the application and sign its update feed.

## Costs of distributing these binaries

As checked December 16, 2026, [GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) allows up to 1,000 assets under 2 GiB each per release and lists no aggregate size or bandwidth limit. Public release downloads incur no separate per-user or per-GiB GitHub charge. This is suitable for public software distribution. Store code and small fixtures in ordinary Git. [GitHub blocks regular files larger than 100 MiB](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github).

[Git LFS](https://docs.github.com/en/billing/concepts/product-billing/git-lfs) meters usage against the repository owner. Free and Pro include 10 GiB each of storage and monthly download bandwidth. Team and Enterprise Cloud include 250 GiB each. [The calculator](https://github.com/pricing/calculator?feature=lfs) lists $0.07 per additional GiB-month stored and $0.0875 per additional GiB downloaded. Every new version of a binary adds the full file size. A zero spending limit may block usage. With no other LFS usage, 1,000 downloads of all six libraries in one month would transfer about 359.24 GiB. LFS bandwidth overage would be about $30.56 on Free or Pro, or $9.56 on Team or Enterprise Cloud. The same downloads of release assets cost $0. This calculation excludes the app ZIP, private project sharing and internet provider fees.

## Proposed project sharing

This section describes a design for a future integration. The Mac release has no new login requirement, hosted database or peer synchronization.

1. **Identity.** Offer GitHub sign-in when someone chooses Share. Reuse Grotto's identity integration with a separately authorized Outpace client, system browser, state and PKCE. Resolve a typed username to the [stable GitHub user ID](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/best-practices-for-creating-an-oauth-app). Show the recipient before sending an invitation. Require acceptance and register a public key for each approved device. Never pass GitHub access tokens to peers or the CAD agent.
2. **Permissions.** Add project sharing to Grotto as a separate service permission. Use owner, editor and viewer roles for each project. Existing compute allocation and endpoint grants must never grant CAD access. A project invitation must never grant compute, shell, disk or wider network access. Issue short-lived credentials scoped to a device, project, permitted operations and membership version. Apply the same checks to desktop, MCP and HTTP requests.
3. **Coordination.** Use [Render Postgres](https://render.com/docs/postgresql) behind the service for project IDs, memberships, pending invitations, revocations, approved device keys, branch head hashes and expiring availability records. A pointer refers to a content hash and a device that has it. Keep filenames, prompts, raw CAD, private keys and local paths off the coordination server. Rate-limit discovery and retain minimal audit events.
4. **Transfer.** Reuse the Grotto Link connection and relay code where practical. A [WireGuard](https://www.wireguard.com/) tunnel protects the connection between devices. Limit it to a project transfer endpoint. The endpoint independently authorizes each manifest and object request. Only serve allowlisted objects in a signed project snapshot. Prefer direct connections and support encrypted relay fallback for networks that block a direct path. Relay traffic can incur separate provider charges.
5. **Editing.** Start with the portable revision archive. Use immutable manifests, checksummed chunks and a base revision per edit. Show exactly which CAD, attachments and project notes are included. Exclude private chats, credentials and debug logs by default. Transfer missing chunks, verify them locally and advance the shared branch only when the parent still matches. Concurrent edits produce separate branches with an explicit merge or choice. Never synchronize live SQLite files.
6. **Availability and deletion.** At least one device with the requested data must be online. To serve an offline team, optionally add an always-on replica or client-encrypted object storage. A relay cannot supply missing objects. Local Empty Trash must leave shared copies alone. Use separate owner actions for revoking access and deleting a shared project. Revocation can block future transfers and rotate keys, but cannot take back previously downloaded copies.

Before enabling sharing, test two Macs with a shared project and a second private project, interrupted transfers, concurrent edits, a renamed GitHub account, a revoked device, a blocked direct connection and an offline owner. Verify that neither peer can request an unshared object by guessing a hash. Test the same flows through MCP and HTTP.

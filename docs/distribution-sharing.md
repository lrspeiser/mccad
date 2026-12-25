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

<a id="share-a-native-project-in-outpace-01933"></a>

## Share a native project in Outpace 0.19.35

Project sharing is optional and experimental. **Share** exchanges accepted CAD revisions, brief notes and optionally the original brief attachments. It uses your GitHub identity and the signed Grotto Link helper on your Mac. You can continue working while a collaborator is offline. Neither person needs to host a server or turn on compute sharing.

### People with different AI plans

One person can own the integrated design and invite individual GitHub accounts. Membership in an existing source repository or team does not grant access here. Each person connects their own provider on their Mac. You can choose different quality levels on different Macs. The shared snapshot contains accepted main history and brief notes, plus attachments when enabled. Personal agents, conversations, quota readings, previews and unmerged branches stay local. Record agreed interface dimensions, assumptions and unresolved risks in the brief so teammates can use them.

Assign someone to integrate changes. Sync before editing and review conflicting revisions together. Automatic sync does not combine competing geometry. For independent long-running changes, use local branches and integrate reviewed work on main, or share individual subsystems as separate projects.

### Invite someone

1. Choose **Projects → ••• → Shared with me → Continue with GitHub**. Enter the one-time code on GitHub and review its permissions. Both the official GitHub CLI and Grotto Link ship in the Mac app. The browser approval is for GitHub CLI and can cover all private repositories, organization reads and gists. Existing CLI users may select **Use existing GitHub CLI sign-in**. [GitHub login documentation](https://cli.github.com/manual/gh_auth_login) and [permissions](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps).
2. Open a saved native design on its main branch. Choose **Projects → ••• → Share project…**. Decide whether to include all current and future brief attachments. Review the entire revision history and documents before selecting **Create private project**. This creates a dedicated private repository in your personal GitHub account. It does not publish to the Outpace software repository.
3. Enter a GitHub username, click **Look up** and check the account name and numeric ID. Choose **Invite** to grant that account write access to this project's repository. Only invite people you trust to edit it.
4. On the receiving Mac, choose **Projects → ••• → Shared with me → Refresh list**. Confirm the sender and repository before accepting. If you already have access, including on another Mac signed into the same account, choose it in the list or paste the full repository name and choose **Request access**.
5. Compare the full device fingerprint with the other person using a separate trusted channel. Also compare the owner fingerprint with the original Mac. On the owner's original Mac, click **Refresh**, check the request and choose **Approve Mac**. Each device has its own keys.
6. On the receiver, **Refresh** and **Sync now**. The received design opens as an editable model. Outpace generates fresh geometry locally and can download the CAD library on first use. If rendering fails, fix the library issue and sync again.

### Exchange changes

**Sync now** publishes saved edits to the encrypted GitHub master or receives a newer version. For a direct transfer, sync the sender, choose **Offer via WireGuard**, then sync the other Mac during the 90-second offer. The sender reports success only after a signed receipt for the complete encrypted object. The receiver checks the digest and decrypts and rebuilds the project separately. A receipt alone does not verify a successful CAD rebuild.

The Mac app preselects automatic sync when creating or joining a project. Clear the checkbox for manual sync. Existing preferences stay in place. Automatic sync checks roughly once a minute while that design is open and idle with the sharing sheet closed. When the app publishes an automatic update it also starts a short offer. If a direct connection fails, the receiving Mac can fetch the same encrypted snapshot from GitHub. Direct connections still need GitHub for membership, coordination and the current revision. With no internet, local edits stay on disk until a later sync. Closing the app or closing the design stops automatic checks. The MCP and HTTP servers can also request a sync explicitly.

Concurrent changes create an **Incoming** branch. Open both versions from **Files**, then return to the main design and choose **Share**. **Keep local** publishes your edits and retains the incoming branch. **Use incoming** keeps your previous version as a **Local copy**. A changed head requires review again. There is no automatic merge of CAD solids. If GitHub rejects a simultaneous write, refresh and sync again.

### Scope and access

- The share contains the native main revision and its portable history, including metadata saved in those revisions. Original brief attachments are opt-in at creation. Turn off automatic sync before making changes you intend to keep private. Side branches, STEP placement boards, separate viewer results, inventory, chat history, credentials, logs and local settings stay on the device. A history or attached file can itself contain sensitive text.
- The maximum encrypted snapshot is 32 MiB including archive encoding. The usual brief file limits also apply. Each publication uploads a fresh encrypted snapshot. Repository history grows over time. This release does not implement large-file deduplication, corporate organization accounts, read-only membership or a hosted Grotto project directory.
- GitHub stores encrypted snapshots, a signed index and device roster, public keys, GitHub identity metadata and encrypted offer messages. Commit timing and sizes are visible. Outpace uses the local CLI credential with GitHub, never as the peer credential. It signs the index with Ed25519, wraps a fresh AES-GCM snapshot key for each approved device using X25519 and HKDF, and pins the first owner fingerprint locally. Verify it on first join. A GitHub collaborator can still damage repository history or interrupt service.
- Grotto Link serves only encrypted chunks from a temporary transfer directory. Project access grants no Grotto compute, shell, machine rental or general filesystem access. The transfer uses the bundled macOS helper. No changes to Grotto cloud or Render are required.
- **Remove Mac** removes one device from future encryption. **Look up → Revoke** removes a user's GitHub access and associated devices. Verify the result with **Refresh**. Previously downloaded data and historical ciphertext cannot be recalled. **Disconnect** removes the local binding and cached snapshot. Empty Trash also removes those two files for purged projects. Neither operation revokes an account or deletes the remote repository.
- Keys live in the local workspace's `sharing` directory in owner-only files. The original owner device is the approval authority. Secure its backup. There is no recovery service for a lost owner key. If needed, a still-authorized editor can export the readable design and start a new private share. Keep your own backups.

### MCP and API

Use `project_share` on the desktop or local stdio server. The authenticated local endpoint is `POST /v2/projects/share` with only the inner request object. The multi-tenant and hosted team services reject sharing operations. These commands never require pasting a GitHub token into chat.

| Action | Inputs or result |
| --- | --- |
| `list`, `identity`, `inbox` | Local bindings, signed-in GitHub user, or filtered invitations |
| `lookup` | `username` returns canonical login and numeric account ID |
| `create` | `project`, pinned `revision`, optional `include_attachments` and `auto_sync`. Returns `repo` |
| `invite`, `revoke` | `repo`, `username`, confirmed `github_id` |
| `join` | `repo` and optional numeric `invitation` and `auto_sync`. Returns the device fingerprint when pending |
| `status` | `repo` returns devices, approval requests on the owner Mac, changes and conflicts |
| `approve`, `revoke_device` | `repo` and the full verified `device` fingerprint |
| `automatic` | `repo` and `enabled`. Controls the Mac app's idle sync |
| `offer` | `repo`, optional `seconds` from 15 to 240. Run on the sender concurrently with receiver sync |
| `sync` | `repo`. Choose `transport` of `auto`, `github` or `wireguard`. The last requires direct delivery for an incoming revision |
| `resolve` | `repo`, local `revision`, `choice` of `local` or `remote` |
| `disconnect` | `repo`. Removes this workspace's binding and ciphertext cache |

Mutations require explicit `confirm: true` after reviewing the scope. For an incoming model include `render: true` to request STEP and viewer assets. Inspect `state`, `transport`, `run` and any `render_error`. An offline state is a retry, not a published change.

```json
{"request":{"action":"lookup","username":"octocat"}}
```

```json
{"request":{"action":"sync","repo":"owner/outpace-0123456789abcdef","transport":"auto","confirm":true,"render":true}}
```

### Account, project activity and optional compute

Choose **Share** to see recent devices, saved edits, the last sync time and the most recent transport. Automatic sync, sharing activity manually or enabling compute publishes a signed, encrypted device update in the private repository. A device shows as away after 165 seconds without an update. Each revision uses a new key, so peers appear again when they sync. Activity reflects saved local changes and recent publication, without live keystrokes, chat content or a cursor feed.

**Distributed compute on this Mac** starts off. Confirm it separately on at least two approved Macs for that project. Keep the design open, sync local edits and select **Run distributed study**. Use **Share activity now** on the other idle Mac to handle work immediately. Choose **Check results** on the initiating Mac. The two studies use the computers you approved. The SDK does not sign users up for paid jobs or enroll computers in the general Grotto worker fleet.

* **Sketch mass** rebuilds a saved custom design at 2–24 different dimensions without changing its revision. Enter the sketch and dimension IDs defined in the model. For a native plate with the outline sketch, try `outline`, `width`, and `80, 90, 100, 108`. A mass result uses volume and assigned density. Evaluate strength and fit separately.
* **Carrier benchmark** splits a separate design space across Macs using the stock carrier model. The screening assumptions and synthetic materials apply to the benchmark alone.

Turn off compute on the project to stop new jobs, including while offline. Signing out clears the local compute permissions and detaches the app from GitHub. It leaves the external CLI account intact. Revoke the CLI authorization on GitHub if needed. An already running calculation can finish. Project revisions invalidate outstanding jobs. A job can use up to eight approved devices and expires after 15 minutes. Results come from trusted peers. Confirm important decisions independently.

Use MCP `grotto_project` or authenticated local HTTP `POST /v2/projects/grotto`. HTTP takes the inner request object. All writes require `confirm: true` following user approval. Automatic sync is off by default for API requests. The helper never needs a GitHub password, personal access token or SSH key in chat.

| Action | Operation |
| --- | --- |
| `account`, `sign_in`, `sign_out` | Start sign-in, poll account status or disconnect. For an existing authorized CLI session, send `use_existing: true` with sign-in. Keep pending browser codes private. |
| `shared` | Review pending invitations, accessible private Outpace repositories and local links. Accept via `project_share` with `join`. |
| `presence`, `pulse` | Read activity or publish this device's status. An opted-in idle pulse can process one bounded calculation. |
| `compute_permission` | Set `enabled` on this Mac for this repository only. This requires a separate explicit user decision. |
| `compute_start`, `compute_status`, `compute_cancel` | Send a fixed recipe, inspect progress and output, or withdraw the job. Supply `repo` for every project-specific action. |

```json
{"request":{"action":"compute_start","repo":"owner/outpace-0123456789abcdef","recipe":{"kind":"sketch_mass.v1","sweep":{"feature":"outline","dimension":"width","values_mm":[80,90,100,108]}},"confirm":true}}
```

### SDK and release builds

The [Python SDK](../grotto_sdk) is vendored from Grotto project SDK 0.1.0, commit `5d1a4a1`. It handles sign-in, device keys, Grotto Link, signed project activity and work distribution. [Outpace's adapter](../mccad/sharing) supplies GitHub access checks, the private repository transport, CAD revisions and numerical recipes. The app creates a sharing identity per project and GitHub account on this device when creating or joining a project. This is a GitHub-backed project network. No separate grotto.is dashboard account or Render service is provisioned.

For a signed build set `GROTTO_LINK_DIR` to Grotto's `releases/link/0.3.5` directory and optionally supply the official 2.107.0 arm64 macOS ZIP as `GH_CLI_ARCHIVE`. The installer checks the hashes before copying the helpers and their license notices. Review the pins in [install-sharing.sh](../desktop/install-sharing.sh) before upgrading either helper.

### Validation limits

Two isolated workspaces with different device keys on one Mac exercised a private GitHub repository, enrollment, direct Grotto WireGuard transport, catch-up with the sender stopped and conflicting edits. The automated suite exercises separate users and invitations with a simulated GitHub service. Cross-Mac networking and live invitations to another account remain unverified.

To repeat the hardware check, use a disposable design on Mac A and an unrelated private design on Mac B. Follow the invitation steps. Before normal sync, start an offer on A and use `wireguard` on B. Match both SHA-256 receipts, the CAD revision, the reopened STEP volume and the attached brief. Verify that the unrelated project remains private. Stop A, publish a change from B and reopen A to check GitHub catch-up. Edit on both Macs before publishing and verify both branches. Finally remove B and verify that a new snapshot cannot be opened on that device.

# Connect design files to a project

In Outpace 0.19.101 and later, **Connections** lets Outpace and its MCP clients read a folder or file on this Mac. Your chat provider and your file storage have separate sign-ins. Connecting a source does not invite teammates, publish changes or give Outpace permission to edit the original files.

1. After verifying chat for the first time, choose a source or **Skip for now**. Later, open the project and choose **Outpace → Settings → Connections** or **Projects → … → Connections**. The **+** beside the composer also opens **Connect project files**.
2. Check the project name and branch. Choose a specific file or a folder containing only material you can share with the model. Folder access includes supported files below it. Avoid keys, credentials and unrelated work.
3. Approve **Connect read-only**. Try asking “What does the design brief say we still need to test?” or “Open the STEP assembly in this folder and check how the parts fit.” A successful read of a document does not establish that CAD was imported.
4. Choose **Disconnect** to stop new reads. Existing messages, imported geometry and local copies remain. Project sharing does not copy access grants to another Mac.

## Continue an existing conversation

When Outpace needs access, choose **Get project files** under the question. You can also say “try getting the files again.” Outpace can fill in a GitHub link you supplied earlier in this project. Check the location, sign in if needed and choose **Connect read-only and continue**. The request resumes in the same conversation. Cancel to keep the draft. A model cannot approve a location for you.

When a folder contains a single STEP compressed as a .step.zip or .stp.zip, Outpace can open it directly. Each archive must contain exactly one unencrypted STEP at the top level, with a maximum of 32 MiB both compressed and uncompressed. For a general ZIP, extract it first and select the relevant folder.

## Choose a source

| Source | How to connect | What changes later |
|---|---|---|
| GitHub | Use the GitHub account already connected to Outpace, sign in with GitHub or choose an existing GitHub CLI login. Paste a repository, tree or blob URL. A folder URL limits access to that subtree. | Outpace records the commit. Reconnect the same link to refresh. Use a commit permalink for a branch name containing slashes. |
| Google Drive, iCloud Drive, Dropbox or OneDrive | Select a downloaded file or synced folder in Finder. Export cloud-only documents as PDF or text. | A selected folder reflects supported additions and updates. Reconnect if an individually selected file is replaced. |
| CAD exports | Export STEP, IGES or BREP from your CAD application to a dedicated folder. Choose that folder in Finder. | Save a fresh export after changing the native model. This does not connect to a CAD vendor’s live feature history. |
| Git checkout | Select a local working folder, including GitLab or Bitbucket projects. Download Git LFS objects first. | Pull updates in your Git client. Outpace never runs project scripts. |

Paste a question and one GitHub repository, folder or file link into chat and press **Send**. Outpace shows the location for review, even on the first message. Sign in if prompted and choose **Connect read-only and continue**. If the folder is already connected, choose **Send using project connections**. For a one-time review in a visible Codex or Claude Code session, choose **Other ways to open this link…**. Browser permissions depend on that client.

GitHub CLI sign-in can have broader permissions than the folders you connect. The Outpace source tool only performs reads within approved locations. An external client may also have independent permissions outside Outpace. Review your GitHub account permissions separately.

## Use the same connections over MCP

Call `project_sources` on the local Outpace MCP server with the project and branch. An in-app chat gets its project and branch from the active turn. Neither interface lets a model grant itself new access. Team servers do not expose these local grants.

```json
{"request":{"project":"fixture","branch":"main","action":"list"}}
```

Use the returned `source` identifier in subsequent requests. Choose `browse` for a folder and `read` for text, CSV, JSON, Markdown, PDF or DOCX. The path is relative to the connected folder. Leave it empty for a single file. Continue at `next_offset` and pass `expected_sha256` to check for changed content. PDF and Word text extraction can be incomplete.

```json
{"request":{"project":"fixture","branch":"main","action":"stage","source":"0123456789abcdef0123456789abcdef","path":"exports/fixture.step"}}
```

Pass the returned `registered` object to `cad_import` for STEP, IGES or BREP or to `eda_import` for KiCad. Staging creates an immutable local copy and returns a digest. It does not apply changes to the design. Connected reads are limited to 32 MiB per file. Use **Open CAD…** for larger models. Hidden entries, symlinks, submodules, executable scripts and unsupported native formats are excluded.

During the same in-app chat turn, pass the connected `cad_import` handle to `geometry_query` with `source.kind` set to `exchange`. Use the returned references and the same import handle in `geometry_measure` with `publish` set to `false`. Measurements use a checked STEP copy. A later turn must stage and import the file again. This leaves the project's active design unchanged.

# How people use Outpace

Outpace is an API-driven CAD service. An agent supplies a design brief or an edit, the service runs CAD and verification, and the user reviews the resulting files. The agent and the viewer can be different applications.

## Run it locally or share a project server

| Mode | How it works |
|---|---|
| Local | Run Outpace on your computer. A compatible agent starts `python -m mccad.mcp` over stdio, or calls the loopback HTTP API. The CAD workers and output directory stay on your machine. |
| Team server | Run one copy of the authenticated HTTP service on a private machine or deployment with persistent storage. Authorized clients use the same project credentials and service URL. They see the same project history, source assets and immutable output bundles. An HTTP-capable agent can connect through a client or adapter. |

The present service supports local stdio MCP and an authenticated HTTP API with project-scoped storage. The included HTTP launcher binds to loopback. A team deployment owns HTTPS, network access, credential distribution, backups, and the installation of pinned vendor files. Managed accounts, sharing invitations and a hosted viewer are product work beyond the current service. [HTTP and MCP configuration](revisions.md)

```mermaid
flowchart LR
    User --> Agent["Your LLM or agent client"]
    Agent --> Service["Outpace via MCP or HTTP"]
    Service --> Project["Project revisions and checked artifacts"]
    Project --> Viewer["3D viewer or CAD program"]
    Viewer --> User
```

## Share files and review changes

Share a STEP and GLB with any teammate who can open them, or keep everyone working from the same server project. A STEP carries the exact geometry for downstream CAD. A GLB is a lightweight review copy. ZIP bundles include drawings, BOMs and check results for the revision that generated them.

1. Ask your LLM to design something in an Outpace project.
2. Open the resulting 3D model. Inspect the parts and refer to the names, dimensions or clearances that matter.
3. Tell the LLM what to change and which revision to use. The agent submits the updated requirements or assembly operations against that revision.
4. Open the new viewer file next to the old one. Compare the changed CAD and checks. The revision history retains both.

Project writes require the expected base revision, so an agent cannot silently overwrite a teammate's newer design. Each generated bundle has its own signed handle and file hashes. The same revision and files can be retrieved by more than one authorized client. A plain exported file remains portable on its own. [Try this workflow on a new robot](robot-trial.md)

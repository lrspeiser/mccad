# In-app chat using a subscription

The [Mac app pilot](mac-app.md#work-in-cad-chat) now has an in-app pane with a deterministic local plate demo and an adapter for an installed Ollama model. A turn streams replies and stages signed CAD options through a project-pinned MCP profile. The user applies a selected option in the viewer. The external MCP connection is also available.

The subscription routes below are planned. Live entitlement, token renewal and distribution checks are open work. Provider documentation checked December 13, 2026.

## Provider routes

| User account | Proposed in-app route | Release conditions |
|---|---|---|
| ChatGPT Plus or Pro | Pilot OpenAI's Sign in with ChatGPT plan usage in an eligible local build. Use OAuth through the system browser and the documented Codex app-server integration for agent turns and McCAD MCP tools. | Verify the eligible account and build type, granted plan usage, real CAD tool calls and token renewal. OpenAI uses its Responses API behind the plan route. Its guide covers open-source tools, locally run personal projects and selected private clients. Confirm McCAD's distribution and license eligibility before advertising this option. Paid or remotely hosted distribution requires provider access. [OpenAI eligibility and usage](https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt) · [App-server adapter](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server) |
| Google AI plan | Connect to the unmodified local Antigravity runtime as an Agent Client Protocol (ACP) client with Google sign-in. Configure McCAD with Antigravity's supported MCP setup. | Google permits third-party UIs over the official runtime. Validate auth, actual MCP calls and per-plan limits on the supported installed version. Users keep their existing Google account, quota and overage settings. [Google ACP interface](https://antigravity.google/docs/ide/extensions/acp/) · [MCP setup](https://antigravity.google/docs/cli/mcp/) · [Wrapper terms and restrictions](https://antigravity.google/docs/faq/) · [Plan quotas](https://antigravity.google/docs/plans/) |
| Claude subscription | Add external Claude Code setup first. Investigate running the published, unmodified local Claude Code binary from the pane with its supported streaming interface. Sign-in stays in Claude Code and usage stays on the user's account. | Anthropic permits products to run the unmodified binary under its Commercial Terms and stated conditions, with its authentication options intact. A native Claude account login managed by McCAD and a standalone plan-backed Agent SDK integration are outside the documented third-party route. Confirm the specific wrapper and distribution arrangement, test subscription usage with a CAD call, and keep external handoff available. [Anthropic integration terms](https://code.claude.com/docs/en/legal-and-compliance) · [Claude Code streaming](https://code.claude.com/docs/en/headless) · [Subscription sign-in](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan) |

Implement billing through a user-configured API or enterprise provider as a separate opt-in connection where useful. Show the selected account and billing mode before sending. A quota, login or eligibility error pauses that adapter and leaves the design open for inspection or an external client.

## How the pane works

- Keep a local conversation record tied to a project and revision with opt-in attachments. CAD files stay in the local project or selected team workspace. Display the prompts, attachments and tool context supplied to the cloud provider. Connect only the workspace and project tools needed for the current user.
- Give adapters a common lifecycle for available runtimes, provider sign-in/account state, starting and resuming a conversation, streamed content and tool events, permission requests, cancellation and run status. Keep provider credentials in the official runtime or protected app storage for McCAD's own OAuth integration.
- Use a child process for the supported agent runtime. Give it a minimal working directory and scoped McCAD connection. Restrict file access to granted assets and gate shell or network permission requests separately from CAD edits. Avoid inheriting a separately billed API key into a subscription session.
- Register the same signed McCAD service that external clients use. Each turn references the active project, branch, base revision and allowed tool profiles. Attachments and selection images are explicit choices. The shareable project records CAD operations and evidence references, with private chat and credentials kept in the selected local account.
- Show the assistant response beside concrete activity such as **Regenerating bracket**, **Two variants ready** or **Clearance conflict**. The user can open a variant, select an issue, adjust an allowed dimension or apply an exact preview. Committing, approving a release and changing account settings have distinct permissions.
- Support cancel, provider reconnect and resume, a quota summary where available, manage-usage links and provider disconnect. Queue state is recoverable from the CAD engine after a chat disconnect. Preserve a headless external-agent path through the existing local MCP configuration.

## Build and verify

| ID | Task | Pass condition |
|---|---|---|
| CHAT-01 | Pane and adapter contract | Implemented the local demo, streamed model responses, real CAD previews and approval in the pane. Verified restart after an accepted change. Recovery during an active job remains open. |
| CHAT-02 | ChatGPT plan pilot | Sign in with an eligible Plus or Pro account on a supported build, complete a CAD turn with plan usage and reopen it after token renewal. Test denied scope and quota errors. Record eligibility before distribution. |
| CHAT-03 | Google AI plan pilot | Sign in to the official Antigravity runtime through ACP. Complete the same CAD turn through registered McCAD tools, test permission dialogs and verify session resume, account choice and quota handling. |
| CHAT-04 | Claude Code path | Confirm the published-client arrangement, open the official login with all available methods preserved and test one subscription-backed CAD turn via streamed events. Document external CLI handoff as the supported path until verified. |
| CHAT-05 | Release checks | Exercise disconnect/revoke, project switching, private transcript handling, stale viewer state, missing runtimes, provider outage and attempted edits beyond the project scope. Show that ordinary CAD revisions and STEP exports reopen while completely offline. |

The first live adapter can ship once one provider passes, independent of the other providers' eligibility. Add an option to the signed Mac release only after its real account, quota, tool authorization and recovery tests pass.

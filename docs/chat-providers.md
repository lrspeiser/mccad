# In-app chat on Mac

[Connect your client](connect-agent.md) before starting a project. Outpace 0.19.93 offers three in-app choices. Use the client installed on your Mac with your own account and billing settings.

| Provider | How the conversation runs |
| --- | --- |
| ChatGPT | The [Codex CLI](https://developers.openai.com/codex/cli/) checks for ChatGPT sign-in. Agent mode supports project sessions and steering a running turn. |
| Claude | The unmodified [Claude Code CLI](https://code.claude.com/docs/en/headless) runs one turn with project-specific Outpace MCP tools. See Anthropic’s [integration terms](https://code.claude.com/docs/en/legal-and-compliance). |
| Gemini | The [Antigravity CLI](https://antigravity.google/docs/cli/headless/) runs the request using its configured model. Select Gemini in that client. See Google’s [runtime terms](https://antigravity.google/terms/). |

All three routes keep the Outpace composer open. CAD previews, tool progress and submitted project updates appear in Outpace. Applying a preview remains a separate decision. Claude and Gemini start a fresh client task with the current brief, recent messages, shared updates and relevant project references each turn. Their desktop apps do not automatically mirror private chat transcripts. A queued message on these clients waits for the current turn to finish.

The selected provider receives relevant chat and CAD context when you send. Review sensitive project material before switching providers. Keep account tokens and API keys out of chat and project files. The separate experimental ChatGPT plan adapter below is disabled by default.

## Try the private local ChatGPT pilot

OpenAI's eligibility rules apply to the build and account. On an eligible personal Mac, launch the installed app with the pilot flag. [OpenAI eligibility and usage](https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt)

```sh
MCCAD_CHATGPT_LOCAL_PILOT=1 /path/to/Outpace.app/Contents/MacOS/McCAD
```

1. In **CAD Chat**, choose **ChatGPT plan**, then **Continue with ChatGPT**. Sign in and approve the requested plan access in your browser.
2. Choose a model from the account's plan and send a design brief. Outpace shares the prompt, recent chat history, the pinned project and selection, and results from the scoped CAD tools with OpenAI. Each response request sets `store: false`. [Plan inference documentation](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)
3. Inspect the options and apply one in the viewer. Reply text and CAD revisions are local. The provider receives plan-authorized OAuth requests and the app has no API-key billing fallback.
4. Sign out from CAD Chat to revoke the renewable session and remove local tokens. Use **ChatGPT plan usage** to review usage or disconnect the agent in ChatGPT settings. [Session management](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)

This pilot stores one account registration on the Mac. The records live in an owner-only folder under Application Support, outside project exports. A recurring authorization uses the saved registration. The published release gate also needs testing with a live entitled account and a decision on Outpace's distribution and license eligibility.

## Planned provider and pane work

- Keep a local conversation record tied to a project and revision with opt-in attachments. CAD files stay in the local project or selected team workspace. Display the prompts, attachments and tool context supplied to the cloud provider. Connect only the workspace and project tools needed for the current user.
- Give adapters a common lifecycle for available runtimes, provider sign-in/account state, starting and resuming a conversation, streamed content and tool events, permission requests, cancellation and run status. Keep provider credentials in the official runtime or protected app storage for Outpace's own OAuth integration.
- Use a child process for the supported agent runtime. Give it a minimal working directory and scoped Outpace connection. Restrict file access to granted assets and gate shell or network permission requests separately from CAD edits. Avoid inheriting a separately billed API key into a subscription session.
- Register the same signed Outpace service that external clients use. Each turn references the active project, branch, base revision and allowed tool profiles. Attachments and selection images are explicit choices. The shareable project records CAD operations and evidence references, with private chat and credentials kept in the selected local account.
- Show the assistant response beside concrete activity such as **Regenerating bracket**, **Two variants ready** or **Clearance conflict**. The user can open a variant, select an issue, adjust an allowed dimension or apply an exact preview. Committing, approving a release and changing account settings have distinct permissions.
- Support cancel, provider reconnect and resume, a quota summary where available, manage-usage links and provider disconnect. Queue state is recoverable from the CAD engine after a chat disconnect. Preserve a headless external-agent path through the existing local MCP configuration.

## Build and verify

| ID | Task | Pass condition |
|---|---|---|
| CHAT-01 | Pane and adapter contract | Implemented the local demo, streamed model responses, real CAD previews and approval in the pane. Verified restart after an accepted change. Recovery during an active job remains open. |
| CHAT-02 | ChatGPT plan pilot | The private local Swift and Python path is implemented. Controlled tests cover browser callback, ID token verification, denied scope, quota, rotating refresh, sign-out and CAD preview approval. Complete a live plan-backed CAD turn, reopen it after live token renewal and record distribution eligibility. |
| CHAT-03 | Google AI plan pilot | Sign in to the official Antigravity runtime through ACP. Complete the same CAD turn through registered Outpace tools, test permission dialogs and verify session resume, account choice and quota handling. |
| CHAT-04 | Claude Code path | Confirm the published-client arrangement, open the official login with all available methods preserved and test one subscription-backed CAD turn via streamed events. Document external CLI handoff as the supported path until verified. |
| CHAT-05 | Release checks | Exercise disconnect/revoke, project switching, private transcript handling, stale viewer state, missing runtimes, provider outage and attempted edits beyond the project scope. Show that ordinary CAD revisions and STEP exports reopen while completely offline. |

The first live adapter can ship once one provider passes, independent of the other providers' eligibility. Add an option to the signed Mac release only after its real account, quota, tool authorization and recovery tests pass.

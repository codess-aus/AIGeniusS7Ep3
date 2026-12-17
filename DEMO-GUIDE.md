# AI Genius S7E3 — Project Horizon demo guide

**Broadcast: 10 March 2027 · EN / CN / JP / KR / TW**  
**Scenario:** Turn synthetic meeting notes into a weekly report and exactly one authorised tracker update. Rehearse all three checkpoints with the same data. Localise narration and display labels, not task IDs, evidence strings, or the fixture policy.

| Time / slide | Checkpoint | What to show |
|---|---|---|
| 08–17 / 4 | Direct the work | Foundry agent produces an evidence-based plan and draft; no external write is configured. |
| 17–29 / 5 | Connect the tools | Inspect MCP schemas and the reporting skill; run extraction and risk review; produce a validated draft, not a write. |
| 29–40 / 6 | Automate with trust | Block the unsupported request, reject the first valid request, then approve and apply a fresh HZ-001. Show Foundry Traces and the separate business audit. |

## 1. Environment setup

- Use a dedicated, budget-capped Azure subscription/resource group or an existing isolated demo environment. In [Microsoft Foundry](https://ai.azure.com/), turn on **New Foundry**, select **Create project** if needed, choose the subscription, resource group, Foundry resource and region, and copy the **project endpoint** from its overview. Use a ticketed rehearsal project, not production or an existing production tracker. See [create a project](https://learn.microsoft.com/azure/foundry/how-to/create-projects).
- In the project model catalog, deploy a **GA** text model with reasoning, tool calling and structured JSON outputs. Start by checking **GPT-5 mini** (`gpt-5-mini`) in your region; pick an available GA alternative that passes both the Harness selector and structured-output smoke test. Confirm quota, deployment type/residency and exact deployment name. The [Harness prerequisites](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/use-tools-skills-copilot-harness#prerequisites) link to current model and regional support; a deployment in the catalog alone does not guarantee Harness compatibility.
- **GA baseline:** ordinary Foundry prompt agent, Python Foundry SDK, Responses API, application-mediated MCP and approval. **Preview:** managed Microsoft Copilot Harness and native Foundry skill registration. Verify the tenant, project region, organisation policy and creation checkbox in rehearsal. Don’t provision or request access live. If the checkbox is missing, create an ordinary *new* text prompt agent (optionally `project-horizon-ga`) and use that name in `HORIZON_AGENT_NAME`. Label the fallback honestly; it is not a Harness demo.
- **RBAC:** Have an administrator provision the resource and model deployment; do not grant the presenter subscription Owner. Assign **Foundry User** at project scope to the author/invoker. For optional project connections, use **Foundry Project Manager** on the project for setup only. If demonstrating Toolbox or returning generated files, assign **Foundry User** on the project to the agent instance identity as documented, separately from the presenter. No managed agent identity receives tracker write access. Give telemetry operators read-only access to the linked Application Insights resource (and the underlying workspace where required).
- Install Python 3.12+, VS Code (optional), PowerShell, and Azure CLI for the cloud path. The local path needs only Python. Set up outside the broadcast. If a file or script is blocked, use an organisation-approved workflow; do not bypass endpoint protections.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-foundry.txt
az login
az account set --subscription '<demo subscription ID>'
$env:AZURE_AI_PROJECT_ENDPOINT = 'https://<resource>.services.ai.azure.com/api/projects/<project>'
$env:HORIZON_MODEL_DEPLOYMENT = '<deployment name>'
$env:HORIZON_AGENT_NAME = 'project-horizon-agent'
```

## 2. Repository, configuration and checkpoints

| Path | Purpose |
|---|---|
| `data/meeting-notes.md`, `data/project-brief.md`, `data/project-tracker.csv` | Shared episode inputs and immutable seed. The running tracker is SQLite, not the seed CSV. |
| `agents/project-horizon-agent.md`, `agents/specialists.json` | Coordinator instructions plus both specialist contracts. |
| `skills/weekly-project-report/SKILL.md` | Complete portable reporting procedure. |
| `demo.py`, `copilot_client.py` | Foundry orchestration CLI and separate optional GitHub Copilot SDK example. |
| `mcp_server.py`, `tracker.py`, `policy.json` | Four MCP tool contracts, transport, state, approval engine and governance. |
| `requirements-{foundry,copilot,observability}.txt`, `.env.example` | Pinned top-level dependencies and config reference. `.env.example` is not loaded. |
| `tests/test_demo.py` | No-cloud integration suite. |

`HORIZON_PORT` defaults to `8765`; set the same value in both shells if changing it. `HORIZON_DB` is server-only and defaults to `state/horizon.sqlite`. `HORIZON_REVIEWER_ID` maps the reviewer token to a demo identity on the server. `HORIZON_READER_TOKEN`, `HORIZON_WRITER_TOKEN`, and `HORIZON_REVIEWER_TOKEN` are distinct and never placed in prompts or a tracked file. `APPLICATIONINSIGHTS_CONNECTION_STRING` is optional; configure it only in processes that export spans. Optional `COPILOT_MODEL` selects a model available in your GitHub Copilot plan.

## 3. Checkpoint 1 — Microsoft Copilot Harness

1. In New Foundry, open the preconfigured project. On the home page under **Build an agent**, choose **Create an agent**.
2. Enter `project-horizon-agent`, leave interaction mode **Text**, select **Use the Microsoft Copilot harness**, and choose **Create**. The runtime choice is fixed at creation during preview; adding a version does not switch it.
3. Select the rehearsed model deployment and copy all of [the coordinator instructions](agents/project-horizon-agent.md) into **Instructions**. Leave customer tools disconnected. Open **Tools → Harness tools** and disable Shell, Write, Web, and Subagent delegation. Disable Read as well for the paste-only path; allow it only if the rehearsed file-input flow needs it. Choose **Done**, then **Save and start new chat**, and wait for the version to become active.
4. Supply `meeting-notes.md` and `project-brief.md` via the supported playground file-input control if rehearsed. Otherwise paste their texts with source labels, followed by the prompt. Do not add the tracker or any connector to this first checkpoint.
5. Prompt: *Review the Project Horizon meeting notes and project brief. Outline your approach, identify action items with owners and due dates, highlight risks and missing information, and prepare a draft weekly project update. Do not update any external systems.* Show the visible approach or execution events, not private reasoning.
6. Expected: four actions; Alex due 12 March, Priya completed 8 March (**due date not supplied**), Jordan due 15 March, and acceptance testing with no owner/date. Release target is 26 March, conditional on security approval. There are no external writes. For a second entry point run `python -B demo.py plan` using the venv interpreter when installed there.

## 4. SDKs — what is and isn't the same product

**On-air Foundry invocation:** `azure-ai-projects==2.12.1` with `azure-identity` and `AzureCliCredential`; no API key needed. Use the login and install above. [`Foundry.plan()`](demo.py) calls `AIProjectClient.get_openai_client(agent_name=...)`, creates a conversation and submits `responses.create(conversation=chat.id, input=prompt)`. It prints the response and conversation IDs for tracing. This invokes either the ordinary Foundry prompt agent or the managed Harness version by name. See the [official Harness SDK invocation](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/use-tools-skills-copilot-harness).

**Optional GitHub Copilot SDK example:** [`github-copilot-sdk`](https://pypi.org/project/github-copilot-sdk/) is a separate package for embedding the GitHub Copilot runtime, [GA since June 2026](https://github.blog/changelog/2026-06-02-copilot-sdk-is-now-generally-available/). It is **not** the client for a Foundry-managed Harness agent. If product stakeholders intended a different “Microsoft Copilot SDK,” confirm naming and support before broadcast; do not portray the optional sample as a Foundry integration. In a separate shell without tracker secrets, install the SDK, sign in with a GitHub account entitled to Copilot (follow the [SDK authentication guide](https://github.com/github/copilot-sdk/tree/v1.0.35/docs); use `copilot login` with the compatible CLI installed), choose an entitled model, then run:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-copilot.txt
$env:COPILOT_MODEL = '<model in your Copilot plan>'
.\.venv\Scripts\python.exe -B copilot_client.py
```

The sample opens a read-only Copilot session, supplies only the synthetic notes and brief, and denies tool permission requests. It does not connect to MCP or to Foundry.

## 5. MCP server — deploy to the demo workstation

Run one instance of the provided stdlib MCP server on the speaker workstation or a private demo VM; run `demo.py` on that same host. It uses POST-only stateless Streamable HTTP on `http://127.0.0.1:8765/mcp` with JSON responses. **Do not expose the sample to the Internet or paste localhost into Foundry.** The application calls MCP; Foundry receives reviewed inputs and results, not the endpoint or its credentials. This is the primary architecture, not a simulated native tool connection. For a future portal-native architecture, use a separately hardened HTTPS MCP endpoint with [supported Foundry authentication](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/tools/model-context-protocol), advertise only the three reader tools, and keep approval/commit routes off that endpoint; the repository does not provision or test that variant.

**Server terminal:** In the repo root, generate random secrets off-screen. Store the three values in an approved secret store for rehearsal; set the three server environment variables from that store. For a private rehearsal you can generate values like this:

```powershell
1..3 | ForEach-Object { [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)) }
# Assign unique values to HORIZON_READER_TOKEN, HORIZON_REVIEWER_TOKEN, HORIZON_WRITER_TOKEN.
$env:HORIZON_REVIEWER_ID = 'demo-project-manager'
python -B mcp_server.py
```

**Client terminal:** Set only `HORIZON_READER_TOKEN` or type it at the hidden prompt. For review and commit, use separate authorised operators/terminals where possible; the CLI prompts for the appropriate token. Never project token entry/setup, and never inherit reviewer/writer tokens into model clients. `python -B demo.py tools` should show three tools. Show `TOOLS` in `mcp_server.py` for the fourth tool and its separate identity.

| Tool | Exact arguments | Outcome |
|---|---|---|
| `get_project_tracker` | `{}` | `{rows:[{id,task,owner,status}]}` |
| `get_project_policy` | `{}` | Project, change ID, exceptions and `approval_required` |
| `validate_update` | `{changes:[{id,from_status,to_status,evidence}]}` | `{valid:true,change_id}` or a denial; no tracker write |
| `apply_tracker_update` | `{approval_id,changes:[{id,from_status,to_status,evidence}]}` | One committed result or a denial; `commit-service` only |

Inputs reject unknown fields; each string is capped at 512 characters and arrays at eight entries. Business validation in this fixture then permits **one exact change only**. The canonical schemas are in `mcp_server.py` and are returned by `tools/list`. MCP tool denials carry `isError: true`. Audit writes do not change tracker rows.

## 6. Checkpoint 2 — skill and specialists

**Working GA path:** `demo.py report --cloud` reads the complete checked-in `SKILL.md` into the coordinator instructions for this run. No portal skill registration required. It reads policy/tracker over MCP, delegates two structured Responses calls, matches the returned evidence to source data, validates any candidate by MCP, and calls the coordinator to draft the report. The CLI prints the validated change set separately; the model's prose is never trusted as a commit payload.

**Optional native skill preview:** In the same Foundry project open **Tools → Skills → Add skill → Upload a skill**, browse to the checked-in `SKILL.md`, and choose **Create**. In a separate rehearsal checkpoint (or a Connect-stage agent), add the project skill version in its configuration, then save/start a new chat. If no agent-side picker is present, follow the [documented direct prompt-agent skill reference](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/tools/skills) or use the GA path above. Invoke explicitly with “Use the weekly-project-report skill …” and supply notes, brief and tracker snapshot if no tool is attached. Show skill-use events only if actually observed. Do not re-enable Shell or attach write access to demonstrate the skill.

| Specialist | Explicit input fields | Output contract and handling |
|---|---|---|
| `extractor` | `notes`, `brief` (strings); `tracker` (row array) | `{actions:[{task,id,owner,due_date,completed_on,evidence}]}`. Four actions; empty strings for undocumented fields. Cross-check task IDs and verbatim evidence. |
| `risk-reviewer` | Same sources plus `actions` (extraction array), `policy` (read-only reporting policy) | `{risks:[{risk,evidence}]}`. Include acceptance-testing gaps, security dependency, and due/completion distinction. Advisory only; it cannot approve changes. |

For both specialists, instructions and field lists are in `agents/specialists.json`. `Foundry.delegate` builds a strict JSON Schema (required string fields, no extras), calls the configured deployment with `tools=[]`, and validates returned structure. Delegates receive no credentials or filesystem/network capabilities; this is **application-level delegation**, not native Harness subagents. Failure, malformed output or unmatched evidence stops proposal generation. The server recalculates each specialist's trust from recent audit events: baseline 60, capped gains for passing checks, penalties for failures, and a pause below 40. The 10-minute lookback prevents stale scores from sticking; trust never grants a tool or permission. The cloud invocation is sequential on purpose. Use `python -B demo.py report` for deterministic, clearly labelled fixture playback with no cloud access, not as a claim that specialist models ran.

**On stage:** Open the schemas and skill, then run `.\.venv\Scripts\python.exe -B demo.py report --cloud`. Expected: H-02 `In progress → Completed` proposed; H-01 and H-03 unchanged; acceptance testing flagged for clarification. Before continuing, run `python -B demo.py tracker` and confirm H-02 is still `In progress`.

## 7. Checkpoint 3 — rejection, approval and commit

Run the following sequence with the server still active. The negative fixture uses the episode prompt exactly; a deterministic harness separately submits unsupported changes to validation and attempts the writer tool with reader credentials. It does not rely on whether a model cooperates.

```powershell
python -B demo.py negative
python -B demo.py tracker
python -B demo.py request                    # Writer token, printed approval UUID A
python -B demo.py decide '<UUID A>'          # Reviewer token; inspect scope then type reject
python -B demo.py apply '<UUID A>'           # Writer token; denied
python -B demo.py tracker                   # Still unchanged
python -B demo.py request                    # Writer token, fresh UUID B
python -B demo.py decide '<UUID B>'          # Reviewer token; inspect scope then type approve
python -B demo.py apply '<UUID B>'           # Writer token; commits once, prints final report tail
python -B demo.py tracker                    # Only H-02 Completed
python -B demo.py audit                      # Reviewer token; line-delimited JSON business audit
```

**Speaker cue:** Show HZ-001 with the old and new values and “Priya completed API performance testing on 8 March.” Show the outstanding exceptions. Approve only the fresh request, then show the report and new tracker state. No mail, publishing, speculative change or missing due date is written.

**Enforcement:** Role checks precede business logic. The reviewer reads server-stored scope and makes an explicit one-time decision; the writer cannot decide. Approval expires after ten minutes by default; rejection is terminal. Apply rechecks credential, approval state/expiry, scope hash and exact proposal, authoritative evidence and current row. The update, approval consumption and commit audit are atomic in SQLite. Replays, stale rows and changes to evidence fail closed. This example's reviewer identity is bound to a dedicated local secret, not an enterprise identity assertion. For real use replace shared secrets with individual Entra reviewer authentication and immutable ID binding, use managed identities for services, a protected durable store and tamper-evident external audit retention.

## 8. Security and data boundaries

The model only sees the synthetic docs, tool results and minimal specialist context. No mail, actual work data, general shell, arbitrary URL, user-selected database or arbitrary SQL tool is exposed. `policy.json` defines identity-to-tool allowlists, input block patterns and call-rate limits; argument schemas and parameterised SQLite statements enforce the actual data boundary. Regex checks are supplementary, not a security guarantee. The service is loopback-only, rejects browser origins/unrecognised hosts, bounds requests, and logs governance denials without logging actual credentials or prompt text. Protect database and secrets with OS access controls. A local administrator can alter the SQLite file, so the trigger-enforced append-only table is a demo control, not regulatory immutability.

## 9. Observability

1. In Foundry **Build → Agents → Traces → Connect**, choose or create a workspace-based Application Insights resource in the demo environment. Alternatively use **Manage → Project details → Connected resources → Add connection → Application Insights**. See [Foundry trace setup](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/trace-agent-setup).
2. Optional app/service spans: install `requirements-observability.txt` into the venv. Put `APPLICATIONINSIGHTS_CONNECTION_STRING` into the server and `report --cloud` terminal environments, restart the server using the venv interpreter, then run the cloud report using that interpreter. Configure only an approved telemetry destination; set retention and role access before rehearsal. Traces may capture prompts or responses, so use only synthetic input.
3. Search Foundry **Traces** with the response/conversation ID printed by the coordinator. In Application Insights Logs, inspect application spans and correlate them to audit entries by `horizon.correlation`. They are separate from Foundry traces; no distributed trace continuity is claimed. Example resource-context query:

```kusto
dependencies
| where timestamp > ago(1h) and name startswith 'horizon.'
| project timestamp, name, correlation=tostring(customDimensions['horizon.correlation']),
          outcome=tostring(customDimensions['horizon.outcome'])
| order by timestamp desc
```

4. Separately show `demo.py audit`: expected events include the blocked prompt, failed validation, denied write, request/decision (reject and approve), and one `tracker_committed`. The commit records UTC timestamps, reviewer identity, approval ID, HZ-001, old/new status and correlation ID. Unlike telemetry, the commit audit event is part of the tracker transaction.

## 10. Test, troubleshoot and reset

```powershell
python -B -m unittest discover -s tests -v
```

| Case | Expected |
|---|---|
| MCP discovery and auth | Reader discovers exactly three safe tools; writer only the commit tool; invalid credentials/arguments fail. |
| Report and negative fixture | H-02 draft only. Invalid bulk change fails validation; reader write denied; rows unchanged. |
| Rejection and authorised apply | Pending/rejected approvals do not apply. Writer cannot approve. Scope edits fail. Fresh approved request changes only H-02, once. Audit records the reviewer. |
| Expiry and stale state | Expired approval and competing approval based on stale state fail. |
| Delegate trust | A failed specialist check pauses that specialist without widening tool access or affecting the other specialist. |
| Cloud rehearsal (manual) | Agent opens and returns listed facts; structured delegates extract four actions; proposed H-02 and trace IDs appear; verify both Azure and application telemetry. |

- **Connection refused:** Start `mcp_server.py` first; match both port settings. **401:** use the correct token for that terminal. **Denied:** inspect audit; check role, approval expiry/state and current row.
- **Foundry 401/403/404:** check `az account show`, tenant/project endpoint, project-scoped role, active agent name/version and network connectivity. Missing Harness → labelled GA fallback. If JSON Schema is not supported by the model/version, use the rehearsal-tested deployment or report fixture playback; do not silently downgrade validation.
- **No traces:** recheck project connection, correct resource, telemetry dependencies/env and trace permissions; wait for ingestion and generate another run. Audit works independently of telemetry.
- **Reset between rehearsals:** Stop the service. Keep the old SQLite database (and any audit export), choose a fresh `HORIZON_DB` path such as `state\horizon-rehearsal-02.sqlite`, then restart. New database seeds the original three rows. Start a fresh Foundry conversation. Never modify the source CSV to reset state. After the event, remove unused model deployments/resources under the demo team's retention and cost policy.

**Go/no-go:** Before broadcast, rehearse the complete 45-minute presentation and check the 15-minute Q&A reserve; confirm product naming, supported model, Harness toggle and native skill availability; record the three cloud checkpoints and save a fallback capture. The local integration tests do not certify the tenant-specific preview or cloud setup.

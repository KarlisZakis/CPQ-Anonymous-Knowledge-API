# Installation Guide

This folder ships **three different ways** to give an AI coding assistant
access to SAP CPQ's official knowledge base (SAP Help Portal, Knowledge
Base Articles, SAP Community). Pick whichever matches your editor:

| If you use… | Install path |
| --- | --- |
| **GitHub Copilot in VS Code** | [VS Code extension](#1-vs-code-copilot-extension) |
| **Claude Code (standalone skill — recommended)** | [Claude Code skill](#2-claude-code-skill) |
| **Claude Code (MCP server — power-user)** | [Claude Code MCP server](#3-claude-code-mcp-server-power-user) |

All three call the **same anonymous** SAP API. No SAP login is needed. Only
public docs are returned. By default, **no information about you or your
employer leaks** — the tenant identifier headers are empty unless you
opt in (see [Optional: scope to your own tenant](#optional-scope-to-your-own-tenant)).

---

## Prerequisites

| Component | Required for |
| --- | --- |
| Python 3.8+ (already on most systems) | Claude skill, MCP server |
| Node.js 18+ (you have 22 already) | VS Code extension build |
| VS Code with GitHub Copilot enabled | VS Code extension |
| Claude Code (CLI installed) | Claude skill / MCP server |
| Internet access to `*.cloud.sap` and `*.coveo.com` | All three |

---

## 1. VS Code Copilot extension

Gives Copilot two new capabilities:

- **`@sap-cpq` chat participant** — type `@sap-cpq how do I configure approval workflow` in Copilot Chat
- **Two language model tools** — `#sapCpqKbQuery` (full AI answer) and `#sapCpqKbSearch` (fast search only). Copilot's agent mode auto-invokes them when CPQ topics come up

### Install

Open PowerShell in this folder:

```powershell
cd vscode-extension
npm install
npm run compile
npx @vscode/vsce package --allow-missing-repository
code --install-extension sap-cpq-knowledge-0.1.0.vsix
```

Then **reload VS Code** (`Ctrl+Shift+P` → "Developer: Reload Window").

### Verify

1. `Ctrl+Alt+I` to open Copilot Chat
2. Type `@sap-cpq how do I configure approval workflow`
3. You should see a streamed markdown answer + citation links

If `@sap-cpq` doesn't show in the participant picker, ensure GitHub Copilot
Chat is installed and signed in (`Ctrl+Shift+P` → "GitHub Copilot: Sign In").

### Configure (optional)

Open VS Code settings (`Ctrl+,`) and search for **"SAP CPQ Knowledge"**.
All six settings are optional and default to safe (anonymous) CPQ values:

| Setting | Default | Change this if… |
| --- | --- | --- |
| `productVersion` | `2605` | You target a different SAP CPQ release. |
| `ppmsId` | `73555000100800001601` | You're searching a different SAP product (not CPQ). |
| `achComponent` | `CEC-SAL-CPQ` | Same as above. |
| `appName` | `CPQ` | Same as above. |
| `tenantHost` | *(empty)* | You want SAP analytics tagged with your tenant URL — see [tenant section](#optional-scope-to-your-own-tenant). |
| `tenantId` | *(empty)* | Same — your numeric tenant ID. |

---

## 2. Claude Code skill

Self-contained markdown + Python script. No MCP setup, no dependencies
beyond Python stdlib. Best choice if you just want it to "work" and don't
need fancy caching.

### Install

```powershell
xcopy /E /I claude-code-skill\sap-cpq-kb "$env:USERPROFILE\.claude\skills\sap-cpq-kb"
```

(Use `xcopy /E /I` on Windows. On macOS/Linux: `cp -r claude-code-skill/sap-cpq-kb ~/.claude/skills/`.)

That's it. There's no extra config — the skill is auto-discovered by
Claude Code at session start.

### Verify

1. **Restart Claude Code** (close and reopen the CLI window).
2. Inside Claude Code, run `/skills` — `sap-cpq-kb` should appear in the list.
3. Ask any SAP CPQ question naturally, e.g.
   > "What permissions are required to edit Custom Actions?"

   Claude will autonomously decide to invoke the skill (because its
   description triggers on SAP CPQ topics), run `query.py`, and synthesise
   the answer with citations into its reply.

### Configure (optional)

If you ever want to scope queries to your own tenant (for SAP-side
analytics), set these environment variables before launching Claude Code:

```powershell
# PowerShell
$env:SAP_KB_TENANT_HOST = "mycompany-prod.cpq.cloud.sap"
$env:SAP_KB_TENANT_ID   = "12345678"
claude
```

To switch to a different SAP product (S/4HANA, Commerce Cloud, etc.):

```powershell
$env:SAP_KB_PPMS_ID         = "..."   # see SAP product catalog
$env:SAP_KB_ACH_COMPONENT   = "..."   # ACH component code
$env:SAP_KB_APP_NAME        = "..."
$env:SAP_KB_PRODUCT_VERSION = "..."
```

Verify the env vars took effect:

```powershell
python "$env:USERPROFILE\.claude\skills\sap-cpq-kb\query.py" "approval workflow"
```

---

## 3. Claude Code MCP server (power-user)

Same SAP API access as the skill, but exposed via the Model Context Protocol.
Gives you:

- **Persistent in-process cache** (repeated queries are instant)
- **Two distinct tools** (`sap_cpq_kb_query` and `sap_cpq_kb_search`) that
  Claude can pick between
- **Always-on**: the server starts when Claude Code starts and stays warm

### Install

```powershell
pip install mcp

claude mcp add sap-cpq-kb -s user -- python "C:\Users\karli\OneDrive\Documents\ClarityGit\aiExtension\sap_kb_mcp_server.py"
```

(Use `-s project` instead of `-s user` if you want it scoped to one
project only.)

### Verify

1. **Restart Claude Code.**
2. Run `/mcp` — `sap-cpq-kb` should appear as a connected server with
   two tools.
3. Ask any SAP CPQ question. Claude will auto-invoke `sap_cpq_kb_query`.

### Configure (optional)

Edit `~/.claude.json` and add env vars under the MCP server's `env` block:

```json
{
  "mcpServers": {
    "sap-cpq-kb": {
      "command": "python",
      "args": ["C:\\Users\\karli\\OneDrive\\Documents\\ClarityGit\\aiExtension\\sap_kb_mcp_server.py"],
      "env": {
        "SAP_KB_TENANT_HOST": "mycompany-prod.cpq.cloud.sap",
        "SAP_KB_TENANT_ID":   "12345678"
      }
    }
  }
}
```

Restart Claude Code after editing.

### Skill OR MCP server — should I install both?

No. Pick one. They do the same thing. Rule of thumb:

- Default to the **skill** — simpler, no dependencies, no process to manage.
- Switch to the **MCP server** if you find yourself running the same
  queries repeatedly (the in-process cache helps) or if you want Copilot
  in VS Code AND Claude Code to share a single configuration model.

---

## Optional: scope to your own tenant

By default all three clients run **fully anonymously** — no headers
identify your company. Verified by `privacy_audit.py`:

```
✓ No tenant identifiers in any outgoing field.
```

The only personalization SAP gets is your IP address (standard for any
web request) and the text of the questions you ask.

**If** you'd like SAP-side analytics dashboards to attribute queries to
your tenant (e.g. for usage reporting to your SAP rep), set the two
tenant variables in whichever clients you installed:

| Client | Where to set | Variable names |
| --- | --- | --- |
| VS Code extension | Settings UI (search "SAP CPQ Knowledge") | `sapCpqKnowledge.tenantHost`, `sapCpqKnowledge.tenantId` |
| Claude skill | Shell env before launching `claude` | `SAP_KB_TENANT_HOST`, `SAP_KB_TENANT_ID` |
| Claude MCP server | `env` block in `~/.claude.json` | `SAP_KB_TENANT_HOST`, `SAP_KB_TENANT_ID` |

Setting these does **not** change what data SAP returns — the API is
always anonymous-tier. It only affects the `x-dsx-system-identifier` and
`x-dsx-parent-host` request headers used by SAP for analytics.

### Where to find your tenant values

- **`tenantHost`** — the hostname of your CPQ tenant URL, e.g. if you
  log into `https://mycompany-prod.cpq.cloud.sap/admin/...`, then
  `tenantHost = mycompany-prod.cpq.cloud.sap`.
- **`tenantId`** — open Built-in Support inside CPQ, network tab in
  DevTools, look at any `tenantValidation` POST request body, find the
  `tenantId` field (a numeric string).

---

## Health check

If anything stops working later (SAP changes the API, etc.), run from this
folder:

```powershell
python regression_check.py
```

Output ends with `OVERALL: PASS` or `OVERALL: FAIL — see failures above`.
Each of the 4 steps is independently timed and labeled so you'll know
exactly which call broke.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| VS Code: `@sap-cpq` not in picker | Copilot Chat not installed / signed in | Sign into GitHub Copilot |
| Claude: `/skills` doesn't list `sap-cpq-kb` | Forgot to restart Claude Code after copying | Close and reopen |
| Claude: `/mcp` shows `sap-cpq-kb` as "failed to start" | `pip install mcp` not run | `pip install mcp` and restart |
| Any: `regression_check.py` fails | SAP API changed, or network blocked | Check error label per step; if `coveo bearer` fails, suspect API change |
| Off-topic queries return `_AI declined_` | Working as intended — question outside SAP CPQ scope | Rephrase more specifically |

# SAP CPQ Knowledge — for AI coding assistants

Wraps SAP's anonymous **Built-in Support** knowledge endpoints (the same
search panel you get inside SAP CPQ) and exposes them to your AI coding
assistant of choice — so it can look up authoritative SAP CPQ docs,
KBAs, and SAP Community posts on its own instead of guessing.

Three ways to install:

| If you use… | Install |
| --- | --- |
| **GitHub Copilot in VS Code** | Sideload `vscode-extension/sap-cpq-knowledge-0.1.0.vsix` |
| **Claude Code (skill)** | Copy `claude-code-skill/sap-cpq-kb/` → `~/.claude/skills/` |
| **Claude Code (MCP server)** | `claude mcp add sap-cpq-kb -- python sap_kb_mcp_server.py` |

→ **Full step-by-step:** [INSTALL.md](INSTALL.md)

## What you get

Ask your assistant any SAP CPQ question and it gets back:

1. An **AI-generated markdown answer** synthesised from SAP's own LLM
2. **Citations** with clickable links to SAP Help / KBAs
3. **Ranked source documents** for further reading

All anonymous — no SAP login required, only public docs returned.
By default no information about you or your employer leaks (audited
with `python privacy_audit.py`).

## Files at a glance

| File | What it is |
| --- | --- |
| [`INSTALL.md`](INSTALL.md) | Complete install + configuration guide |
| [`openapi.yaml`](openapi.yaml) | OpenAPI 3.0 spec for the underlying SAP endpoints (with examples and curl/Python code samples) |
| [`sap_kb_client.py`](sap_kb_client.py) | Reusable Python client for the 4-call SAP flow |
| [`sap_kb_mcp_server.py`](sap_kb_mcp_server.py) | MCP server exposing the client as 2 tools |
| [`vscode-extension/`](vscode-extension/) | VS Code Copilot extension source (TypeScript) + built `.vsix` |
| [`claude-code-skill/sap-cpq-kb/`](claude-code-skill/sap-cpq-kb/) | Self-contained Claude Code skill |
| [`regression_check.py`](regression_check.py) | 7-second PASS/FAIL health check — run after any SAP API change |
| [`privacy_audit.py`](privacy_audit.py) | Verifies no customer-identifying headers leak |
| [`endpoint_tests.py`](endpoint_tests.py) | Parameter-variation test harness |
| [`probe.py`](probe.py) | Ad-hoc probe of the 4-call flow with one question |

## License

MIT (see source headers).

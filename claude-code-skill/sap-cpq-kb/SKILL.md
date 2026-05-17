---
name: sap-cpq-kb
description: Look up authoritative SAP CPQ information from SAP's official knowledge base (Help Portal, Knowledge Base Articles, SAP Community). Use whenever the user asks about SAP CPQ — configuration (workflows, approvals, pricing, document generation, custom fields), scripting (Global Scripts, Custom Actions, IronPython API), concepts (Quote 1.0/2.0, calculations, product types), or troubleshooting (error symptoms, known issues). Returns an AI-synthesised answer with citations. No SAP login required — runs anonymously against public docs.
---

# SAP CPQ Knowledge Lookup

When the user is working on SAP CPQ (in this codebase, mirrored under
`Honeywell/`), use this skill to fetch authoritative answers from SAP's
official Built-in Support knowledge base before guessing or relying on
training data.

## When to use this skill

Trigger on questions like:

- "how do I configure approval workflow"
- "what permissions are needed to edit Custom Actions"
- "how do I create a quote in a Global Script"
- "why doesn't my document generation pick up the C tags"
- "what's the EXCEEDEDISCOUNT flag"
- any error message or KBA-style symptom in CPQ
- any concept the user is unsure about: Quote 1.0 vs 2.0, calculations,
  workflow conditions, product hierarchies, custom fields, etc.

Don't trigger for:

- Generic programming questions unrelated to CPQ
- The user's own tenant data (this API only returns public docs)
- Conversational chit-chat

## How to use it

The skill folder contains `query.py` — a self-contained Python script that
runs the 4-call flow against SAP's anonymous knowledge endpoints. Invoke it
with the user's question as a single quoted argument:

```bash
python "<path-to-skill>/query.py" "your fully-formed question here"
```

The script prints:

1. The AI-generated markdown answer (when in scope)
2. A "Cited by AI" list of clickable URLs the AI used
3. A "Top sources" list (extra ranked docs the AI didn't necessarily cite)

Pass the user's question as a **complete, self-contained sentence**. The
upstream API has no conversation memory, so vague follow-ups like
"what about scripts?" fail. Rephrase as
"how do I write a global script that creates a quote".

Optional flags:

- `--max-sources N` — how many ranked docs to include (default 5, max 20)
- `--search-only` — skip the AI synthesis, return only ranked sources
  (~250ms instead of ~5s). Use when the user just wants to discover what
  docs exist on a topic.

Example:

```bash
python query.py "how to configure approval workflow" --max-sources 8
python query.py "tax calculation issues" --search-only
```

## After running the query

1. **Read the AI answer first.** It's a fully-formed walkthrough — quote
   the relevant parts back to the user.
2. **Surface the citation URLs.** Always show them — the user may want to
   read the canonical source.
3. **If the AI declined** (you'll see "_SAP's AI declined to answer_" or
   "_question may be too vague_"), look at the top sources instead. They're
   often still useful even when the AI couldn't synthesise.
4. **Consider following up.** If a key source looks especially relevant
   (e.g. an SAP Help page that fully covers the topic), use the
   `WebFetch` tool to read it for more depth, then weave that into your
   answer.
5. **Don't just dump the raw output.** Synthesise it with what the user
   asked. The AI answer is one input among many.

## How to phrase queries well

| ❌ Bad query | ✅ Good query |
|---|---|
| `scripts` | `how do I write a global script that creates a quote` |
| `permissions` | `what permissions are required to edit Custom Actions in Setup` |
| `error` | `why does ProductHelper.CreateProduct return "product is inactive"` |
| `workflow` | `how to configure an approval workflow with two approvers` |

The API rewards full, specific questions. Single-keyword queries get sources
but no AI answer.

## Prerequisites

- Python 3.8+ (uses only stdlib — no `pip install` needed)
- Internet access to `*.built-in-support.cloud.sap` and `*.coveo.com`
- No SAP credentials required

## When this skill doesn't apply

If the user is asking about their own tenant's configuration (a specific
custom field, a deployed workflow on their system, a quote in their data),
this skill can't help — it only sees public docs. Suggest the EnvDiffer
tool (http://127.0.0.1:5050) or the relevant CPQ Setup UI instead.

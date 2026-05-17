"""
MCP server exposing SAP CPQ Built-in Support knowledge as a tool.

Run with stdio transport:
    python sap_kb_mcp_server.py

Optional env vars (defaults target SAP CPQ on the honeywellinc-tst2 tenant —
no tenant data is read, this only scopes which product index Coveo searches):
    SAP_KB_TENANT_HOST       SAP_KB_TENANT_ID
    SAP_KB_ACH_COMPONENT     SAP_KB_APP_NAME
    SAP_KB_PRODUCT_VERSION   SAP_KB_PPMS_ID
"""
import os
import sys
from typing import Optional

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sap_kb_client import SAPKBClient, SAPKBResult  # noqa: E402

mcp = FastMCP("sap-cpq-kb")
_client: Optional[SAPKBClient] = None


def _get_client() -> SAPKBClient:
    global _client
    if _client is None:
        _client = SAPKBClient(
            tenant_host=os.environ.get("SAP_KB_TENANT_HOST"),
            tenant_id=os.environ.get("SAP_KB_TENANT_ID"),
            ach_component=os.environ.get("SAP_KB_ACH_COMPONENT"),
            app_name=os.environ.get("SAP_KB_APP_NAME"),
            product_version=os.environ.get("SAP_KB_PRODUCT_VERSION"),
            ppms_id=os.environ.get("SAP_KB_PPMS_ID"),
        )
    return _client


def _format_result(r: SAPKBResult, max_sources: int) -> str:
    out: list[str] = [f"**Question:** {r.question}\n"]
    if r.answer_markdown:
        out.append("## SAP AI Answer\n")
        out.append(r.answer_markdown)
        out.append("")
        if r.citations:
            out.append("\n### Cited by AI")
            seen: set[str] = set()
            for c in r.citations:
                if not c.url or c.url in seen:
                    continue
                seen.add(c.url)
                out.append(f"- [{c.title}]({c.url})")
    elif r.decline_reason == "too_vague":
        out.append("_SAP's AI did not generate an answer — the question may be too vague. Showing top sources only._\n")
    elif r.decline_reason == "off_topic":
        out.append("_SAP's AI declined to answer — the question may be out of scope for SAP CPQ. Showing top sources only._\n")
    else:
        out.append(f"_No AI answer ({r.decline_reason or 'unknown'})._\n")

    if r.sources:
        n = min(len(r.sources), max_sources)
        out.append(f"\n## Top {n} sources (by relevance)")
        for s in r.sources[:max_sources]:
            doc = f" — _{s.document_type}_" if s.document_type else ""
            out.append(f"- **[{s.title}]({s.url})** ({s.score:.0f}%){doc}")
            if s.excerpt:
                snippet = s.excerpt[:240] + ("..." if len(s.excerpt) > 240 else "")
                out.append(f"  > {snippet}")
    else:
        out.append("\n_No source documents matched._")
    return "\n".join(out)


@mcp.tool()
def sap_cpq_kb_query(question: str, max_sources: int = 5) -> str:
    """Query SAP CPQ's official knowledge base (SAP Help Portal, KBAs, Community).

    Returns an AI-synthesised answer with citations plus ranked source documents.
    Takes ~5 seconds end-to-end (the AI answer is streamed from SAP's LLM).

    USE THIS TOOL whenever you need authoritative SAP CPQ information:
    - Configuration: workflows, approvals, pricing, document generation, custom fields
    - Scripting: Global Scripts, Custom Actions, IronPython API surface
    - Concepts: Quote 1.0/2.0, calculations, product types, hierarchies
    - Symptoms: error messages, known issues, troubleshooting steps

    Each call is single-shot — the upstream API has no conversation memory, so
    every question must be fully self-contained (e.g. "how do I write a global
    script that creates a quote" not "what about scripts?"). To follow up, ask
    a new fully-formed question.

    If you only need to know whether a doc exists (no AI synthesis needed),
    use `sap_cpq_kb_search` instead — it's ~20x faster.

    Args:
        question: Full natural-language question, self-contained.
        max_sources: How many ranked source documents to include (1-20, default 5).
    """
    if not question or not question.strip():
        return "Error: question is empty."
    max_sources = max(1, min(20, int(max_sources)))
    result = _get_client().query(question.strip(), max_sources=max_sources)
    return _format_result(result, max_sources)


@mcp.tool()
def sap_cpq_kb_search(query: str, max_results: int = 10) -> str:
    """Fast search over SAP CPQ's knowledge base — sources only, no AI answer.

    Returns ranked source documents (SAP Help, KBAs, Community) in ~250ms.
    Use this instead of `sap_cpq_kb_query` when you just need to locate
    documents (e.g. "what KBAs exist for tax calculation issues?") and don't
    need the LLM to synthesise an answer for you.

    Args:
        query: Search terms or natural-language query.
        max_results: How many ranked docs to include (1-50, default 10).
    """
    if not query or not query.strip():
        return "Error: query is empty."
    max_results = max(1, min(50, int(max_results)))
    result = _get_client().query(query.strip(), max_sources=max_results, search_only=True)
    return _format_result(result, max_results)


if __name__ == "__main__":
    mcp.run()

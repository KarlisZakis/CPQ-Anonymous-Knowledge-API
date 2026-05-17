#!/usr/bin/env python3
"""
Self-contained CLI for the SAP CPQ knowledge skill.

Wraps SAP's anonymous Built-in Support endpoints:
  1. GET  bis/public/api/token?category=refresh         -> session JWT
  2. GET  bis/public/api/v2/coveoSearchToken            -> Coveo bearer
  3. POST coveo.../rest/search/v2                       -> sources + answer ID
  4. GET  coveo.../machinelearning/streaming/<id>       -> AI markdown answer

Usage:
    python query.py "how to configure approval workflow"
    python query.py "tax calculation" --search-only
    python query.py "how do I write a global script" --max-sources 10

No dependencies — pure Python stdlib.
"""
import argparse
import json
import os
import sys
import uuid
import urllib.error
import urllib.request

BIS = "https://main.live.built-in-support.cloud.sap"
COVEO_ORG = "sapamericaproductiontyfzmfz0"
COVEO = f"https://{COVEO_ORG}.org.coveo.com"
UA = "claude-skill-sap-cpq-kb/0.1"

# Defaults target SAP CPQ. Override any of these via env var if you want to
# point the skill at a different SAP product (S/4HANA, Commerce Cloud, etc.).
CPQ = {
    "product_version": os.environ.get("SAP_KB_PRODUCT_VERSION", "2605"),
    "ppms_id":         os.environ.get("SAP_KB_PPMS_ID",         "73555000100800001601"),
    "ach_component":   os.environ.get("SAP_KB_ACH_COMPONENT",   "CEC-SAL-CPQ"),
    "app_name":        os.environ.get("SAP_KB_APP_NAME",        "CPQ"),
}

# Tenant identifiers — OPTIONAL. Default empty so we don't disclose any
# customer's tenant in `x-dsx-*` headers. Set these env vars if you want
# SAP-side analytics tagged with your own tenant.
TENANT_HOST = os.environ.get("SAP_KB_TENANT_HOST", "")
TENANT_ID   = os.environ.get("SAP_KB_TENANT_ID",   "")


def http(method, url, headers=None, body=None, timeout=60):
    h = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def get_session_jwt():
    code, body = http("GET", f"{BIS}/public/api/token?category=refresh")
    if code != 200:
        sys.exit(f"session token failed: HTTP {code}: {body[:200]!r}")
    return json.loads(body)["token"]


def get_coveo_token(session_jwt):
    headers = {
        "x-dsx-secured-session": session_jwt,
        "x-dsx-system-role": "CPQ",
        "x-dsx-app-name": CPQ["app_name"],
        "x-dsx-ach-component": CPQ["ach_component"],
        "x-request-id": str(uuid.uuid4()),
    }
    # Tenant headers only emitted if env-var-configured (anonymous by default).
    if TENANT_HOST and TENANT_ID:
        headers["x-dsx-system-identifier"] = f"CPQ|{TENANT_HOST}|{TENANT_ID}"
    if TENANT_HOST:
        headers["x-dsx-parent-host"] = TENANT_HOST
    code, body = http("GET", f"{BIS}/public/api/v2/coveoSearchToken", headers)
    if code != 200:
        sys.exit(f"coveo token failed: HTTP {code}: {body[:200]!r}")
    return json.loads(body)["coveoSearchToken"]


def coveo_search(bearer, question, max_results, include_ai):
    body = {
        "q": question,
        "searchHub": "Built-In-Support",
        "numberOfResults": max_results,
        "context": {
            "productName": CPQ["product_version"],
            "bisProductName": CPQ["product_version"],
            "appName": CPQ["app_name"],
            "achComponent": CPQ["ach_component"],
            "language": "en",
            "leadingPpmsid": CPQ["ppms_id"],
            "PPMSIDs": [CPQ["ppms_id"]],
            "userType": "anonymous",
            "userRole": "Anonymous",
            "journeyId": str(uuid.uuid4()),
        },
    }
    if include_ai:
        body["pipelineRuleParameters"] = {
            "mlGenerativeQuestionAnswering": {
                "responseFormat": {"contentFormat": ["text/markdown"]},
                "citationsFieldToInclude": ["mh_product", "documenttype", "mh_alt_url", "mh_category"],
            }
        }
    code, raw = http("POST", f"{COVEO}/rest/search/v2?organizationId={COVEO_ORG}",
                     {"Authorization": f"Bearer {bearer}"}, body)
    if code != 200:
        sys.exit(f"search failed: HTTP {code}: {raw[:300]!r}")
    return json.loads(raw)


def parse_sse_event(block):
    out = {}
    for line in block.splitlines():
        if not line or line.startswith(":") or ":" not in line:
            continue
        k, _, v = line.partition(":")
        if v.startswith(" "):
            v = v[1:]
        if k == "data" and "data" in out:
            out["data"] += v
        else:
            out[k] = v
    return out


def stream_answer(bearer, gqa_id):
    """Return (text, citations, answer_generated)."""
    url = f"{COVEO}/rest/organizations/{COVEO_ORG}/machinelearning/streaming/{gqa_id}"
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Authorization": f"Bearer {bearer}", "Accept": "*/*",
    }, method="GET")
    parts = []
    citations = []
    answer_generated = False
    with urllib.request.urlopen(req, timeout=120) as r:
        buf = b""
        while True:
            chunk = r.read(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n\n" in buf:
                raw_evt, buf = buf.split(b"\n\n", 1)
                evt = parse_sse_event(raw_evt.decode("utf-8", "replace"))
                if "data" not in evt:
                    continue
                try:
                    msg = json.loads(evt["data"])
                except json.JSONDecodeError:
                    continue
                payload = msg.get("payload")
                if isinstance(payload, str):
                    try:
                        payload = json.loads(payload)
                    except json.JSONDecodeError:
                        pass
                pt = msg.get("payloadType")
                if pt == "genqa.messageType" and isinstance(payload, dict):
                    parts.append(payload.get("textDelta", ""))
                elif pt == "genqa.citationsType" and isinstance(payload, dict):
                    for c in payload.get("citations") or []:
                        citations.append({
                            "title": c.get("title", ""),
                            "url": c.get("clickUri") or c.get("uri") or "",
                        })
                elif pt == "genqa.endOfStreamType" and isinstance(payload, dict):
                    answer_generated = bool(payload.get("answerGenerated"))
    return "".join(parts).strip(), citations, answer_generated


def render(question, search_resp, ai_text, citations, answer_generated, max_sources, search_only):
    out = [f"**Question:** {question}\n"]
    if ai_text:
        out.append("## SAP AI Answer\n")
        out.append(ai_text)
        out.append("")
        if citations:
            out.append("\n### Cited by AI")
            seen = set()
            for c in citations:
                if not c["url"] or c["url"] in seen:
                    continue
                seen.add(c["url"])
                out.append(f"- [{c['title']}]({c['url']})")
    elif not search_only:
        gqa = (search_resp.get("extendedResults") or {}).get("generativeQuestionAnsweringId")
        if not gqa:
            out.append("_SAP's AI did not generate an answer — the question may be too vague. Showing top sources only._\n")
        elif not answer_generated:
            out.append("_SAP's AI declined to answer — the question may be out of scope for SAP CPQ. Showing top sources only._\n")

    results = search_resp.get("results") or []
    if results:
        out.append(f"\n## Top {min(len(results), max_sources)} sources (by relevance)")
        for r in results[:max_sources]:
            doc = (r.get("raw") or {}).get("documenttype", "")
            doc_str = f" — _{doc}_" if doc else ""
            score = float(r.get("percentScore", 0))
            url = r.get("clickUri") or r.get("uri") or ""
            out.append(f"- **[{r.get('title','')}]({url})** ({score:.0f}%){doc_str}")
            excerpt = (r.get("excerpt") or "").strip()
            if excerpt:
                snippet = excerpt[:240] + ("..." if len(excerpt) > 240 else "")
                out.append(f"  > {snippet}")
    else:
        out.append("\n_No source documents matched._")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Query SAP CPQ's official knowledge base.")
    ap.add_argument("question", help="The full, self-contained question to ask.")
    ap.add_argument("--max-sources", type=int, default=5, metavar="N",
                    help="Number of source documents to include (1-20, default 5).")
    ap.add_argument("--search-only", action="store_true",
                    help="Skip AI synthesis — return ranked sources only (~250ms).")
    args = ap.parse_args()

    if not args.question.strip():
        sys.exit("Error: question is empty.")
    max_sources = max(1, min(20, args.max_sources))

    session = get_session_jwt()
    bearer = get_coveo_token(session)
    resp = coveo_search(bearer, args.question.strip(), max_sources, include_ai=not args.search_only)

    ai_text = ""
    citations = []
    answer_generated = False
    if not args.search_only:
        gqa = (resp.get("extendedResults") or {}).get("generativeQuestionAnsweringId")
        if gqa:
            ai_text, citations, answer_generated = stream_answer(bearer, gqa)
            if not answer_generated:
                ai_text = ""

    # Print as UTF-8 to survive Windows cp1252 stdout
    out = render(args.question.strip(), resp, ai_text, citations, answer_generated, max_sources, args.search_only)
    try:
        sys.stdout.buffer.write(out.encode("utf-8"))
        sys.stdout.buffer.write(b"\n")
    except AttributeError:
        print(out)


if __name__ == "__main__":
    main()

"""
End-to-end regression check for the SAP Built-in Support knowledge endpoints.

Run from cron or before relying on the MCP server after a long gap:
    python regression_check.py

Exits 0 if all 4 invariants hold, 1 otherwise. Prints a one-line summary per
check, then a final PASS/FAIL line. Designed to detect upstream API drift
(e.g. SAP changes a response shape) before the MCP server fails silently
inside Claude Code.

Invariants checked:
  1. Session JWT  — endpoint returns a 3-segment JWT
  2. Coveo token  — endpoint returns a token with `@mh_permissions="Anonymous"`
  3. Search       — `searchHub=Built-In-Support` produces results AND a `gqa_id`
  4. SSE stream   — emits `genqa.endOfStreamType` with `answerGenerated=true`
                    AND a non-empty markdown answer for a known-good question
"""
import base64
import json
import sys
import time

from sap_kb_client import BIS, COVEO, COVEO_ORG, SAPKBClient


# Known-good query — picked because it has reliably produced an answer across
# all our test runs (May 8, May 9, May 17). If this question ever stops
# producing an answer, that's itself a signal worth investigating.
KNOWN_GOOD_QUESTION = "how to configure approval workflow"
KNOWN_GOOD_EXPECTED_TOKENS = [
    "approval",  # answer should mention approval
    "workflow",  # answer should mention workflow
]


def _decode_jwt_claims(jwt: str) -> dict:
    payload = jwt.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def check(label: str, fn) -> tuple[bool, str]:
    t0 = time.time()
    try:
        info = fn()
        dt = time.time() - t0
        print(f"  PASS  {label:50s}  ({dt*1000:5.0f}ms)  {info}")
        return True, info
    except Exception as e:
        dt = time.time() - t0
        print(f"  FAIL  {label:50s}  ({dt*1000:5.0f}ms)  {type(e).__name__}: {e}")
        return False, str(e)


def main() -> int:
    print(f"SAP Built-in Support regression check  ({time.strftime('%Y-%m-%d %H:%M:%S')})")
    print(f"  BIS:   {BIS}")
    print(f"  Coveo: {COVEO}")
    print()

    client = SAPKBClient(cache_size=0)  # bypass cache
    results: list[bool] = []

    # ---- 1. session JWT ----
    def chk_session_jwt():
        client._refresh_session_jwt()
        jwt = client._session_jwt
        assert jwt, "no token returned"
        parts = jwt.split(".")
        assert len(parts) == 3, f"expected 3 JWT segments, got {len(parts)}"
        claims = _decode_jwt_claims(jwt)
        assert "exp" in claims, "JWT missing exp claim"
        ttl = int(claims["exp"]) - int(time.time())
        return f"3-seg JWT, exp in {ttl//60}min"
    results.append(check("session JWT (/public/api/token)", chk_session_jwt)[0])

    # ---- 2. coveo bearer ----
    def chk_coveo_token():
        client._refresh_coveo_token()
        tok = client._coveo_token
        assert tok, "no Coveo token returned"
        claims = _decode_jwt_claims(tok)
        filt = claims.get("filter", "")
        assert "Anonymous" in filt, f"unexpected permissions filter: {filt!r}"
        assert claims.get("organization") == COVEO_ORG, \
            f"wrong org in token: {claims.get('organization')!r}"
        ttl_h = (int(claims["exp"]) - int(time.time())) / 3600
        return f"Anonymous-tier token, exp in {ttl_h:.1f}h"
    results.append(check("Coveo bearer (/public/api/v2/coveoSearchToken)", chk_coveo_token)[0])

    # ---- 3. search ----
    state: dict = {}
    def chk_search():
        resp = client._coveo_search(KNOWN_GOOD_QUESTION, max_results=5)
        pipe = resp.get("pipeline")
        assert pipe == "BiS Pipeline", f"wrong pipeline: {pipe!r} (searchHub may be broken)"
        results_list = resp.get("results") or []
        assert results_list, "no results returned"
        gqa = (resp.get("extendedResults") or {}).get("generativeQuestionAnsweringId")
        assert gqa, "no generativeQuestionAnsweringId — AI answer broken"
        state["gqa"] = gqa
        state["n_results"] = len(results_list)
        return f"pipeline={pipe!r}, n_results={len(results_list)}, gqa_id={gqa[:8]}..."
    results.append(check("search /rest/search/v2", chk_search)[0])

    # ---- 4. SSE stream ----
    def chk_stream():
        gqa = state.get("gqa")
        if not gqa:
            raise RuntimeError("skipped — no gqa_id from previous step")
        text, citations, answer_generated = client._stream_answer(gqa)
        assert answer_generated, "stream ended with answerGenerated=false"
        assert text and len(text) > 200, f"answer too short ({len(text)} chars) — markdown formatting may be broken"
        # markdown formatting heuristic: presence of '##' header OR numbered list '1.'
        assert ("##" in text) or ("\n1." in text), \
            "answer doesn't look like markdown (no ## header or numbered list)"
        missing = [t for t in KNOWN_GOOD_EXPECTED_TOKENS if t.lower() not in text.lower()]
        assert not missing, f"answer missing expected tokens: {missing}"
        return (f"answer={len(text)}ch, citations={len(citations)}, "
                f"contains {KNOWN_GOOD_EXPECTED_TOKENS}")
    results.append(check("SSE stream /machinelearning/streaming/<id>", chk_stream)[0])

    print()
    ok = all(results)
    print("=" * 70)
    print("OVERALL: " + ("PASS" if ok else "FAIL — see failures above"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""
Probe each endpoint with parameter variations to determine which inputs are
required vs optional. Prints a summary table per endpoint.

Strategy: take a known-good baseline call, then knock out one parameter at a
time and observe the response (status, AI-answer presence, result count, etc.).
"""
import copy
import json
import sys
import time
import uuid
import urllib.error
import urllib.request

BIS = "https://main.live.built-in-support.cloud.sap"
COVEO_ORG = "sapamericaproductiontyfzmfz0"
COVEO = f"https://{COVEO_ORG}.org.coveo.com"
UA = "sap-kb-probe/0.2"


def http(method, url, headers=None, body=None, timeout=60, raw_bytes=False):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except Exception as e:
        return -1, {}, str(e).encode()


# ---------------------------------------------------------------------------
# Baselines / helpers
# ---------------------------------------------------------------------------

def baseline_token_headers():
    return {
        "Accept": "application/json",
        "Origin": BIS,
        "Referer": f"{BIS}/static/shell/index.html",
    }


def get_session_jwt():
    code, _, body = http("GET", f"{BIS}/public/api/token?category=refresh", baseline_token_headers())
    if code != 200:
        sys.exit(f"baseline session token failed: {code} {body[:200]!r}")
    return json.loads(body)["token"]


def baseline_coveo_token_headers(session_jwt):
    return {
        "Accept": "application/json",
        "Origin": BIS,
        "Referer": f"{BIS}/static/shell/index.html",
        "x-dsx-secured-session": session_jwt,
        "x-dsx-system-role": "CPQ",
        "x-dsx-system-identifier": "CPQ|honeywellinc-tst2.cpq.cloud.sap|743870892",
        "x-dsx-app-name": "CPQ",
        "x-dsx-ach-component": "CEC-SAL-CPQ",
        "x-dsx-product-support-ach": "CEC-SAL-CPQ",
        "x-dsx-parent-host": "honeywellinc-tst2.cpq.cloud.sap",
        "x-dsx-fiori-app-id": "",
        "x-dsx-system-id": "",
        "x-dsx-parent-module-id": "",
        "x-dsx-parent-object-id": "",
        "x-dsx-parent-page-main-id": "",
        "x-dsx-parent-page-sub-id": "",
        "x-request-id": str(uuid.uuid4()),
    }


def get_coveo_token(session_jwt):
    code, _, body = http("GET", f"{BIS}/public/api/v2/coveoSearchToken",
                         baseline_coveo_token_headers(session_jwt))
    if code != 200:
        sys.exit(f"baseline coveo token failed: {code} {body[:200]!r}")
    return json.loads(body)["coveoSearchToken"]


def baseline_search_body(q="how to configure approval workflow"):
    return {
        "locale": "en",
        "debug": False,
        "tab": "default",
        "referrer": "default",
        "timezone": "UTC",
        "actionsHistory": [],
        "context": {
            "productName": "2605",
            "bisProductName": "2605",
            "appName": "CPQ",
            "achComponent": "CEC-SAL-CPQ",
            "language": "en",
            "leadingPpmsid": "73555000100800001601",
            "PPMSIDs": ["73555000100800001601"],
            "userType": "anonymous",
            "userRole": "Anonymous",
            "journeyId": str(uuid.uuid4()),
        },
        "fieldsToInclude": [
            "author", "language", "urihash", "objecttype", "collection",
            "source", "permanentid", "mh_product", "documenttype",
            "mh_alt_url", "mh_category", "mh_id", "mh_app_component",
            "mh_preview_url", "date",
        ],
        "q": q,
        "enableQuerySyntax": False,
        "searchHub": "Built-In-Support",
        "sortCriteria": "relevancy",
        "numberOfResults": 5,
        "firstResult": 0,
        "pipelineRuleParameters": {
            "mlGenerativeQuestionAnswering": {
                "responseFormat": {"contentFormat": ["text/markdown"]},
                "citationsFieldToInclude": ["mh_product", "documenttype", "mh_alt_url"],
            }
        },
        "mlParameters": {"filters": {"c_context_bisProductName": "2605"}},
    }


def search_summary(code, raw):
    if code != 200:
        return {"http": code, "err": raw[:120].decode("utf-8", "replace")}
    try:
        j = json.loads(raw)
    except Exception:
        return {"http": code, "err": "non-json"}
    return {
        "http": code,
        "results": len(j.get("results", [])),
        "totalCount": j.get("totalCount"),
        "pipeline": j.get("pipeline"),
        "gqa_id": (j.get("extendedResults") or {}).get("generativeQuestionAnsweringId"),
    }


def fetch_stream(coveo_jwt, gqa_id, extra_headers=None, timeout=60):
    """Returns (status, answer_generated, n_text_events, n_citation_events, err)."""
    headers = {
        "Authorization": f"Bearer {coveo_jwt}",
        "Origin": BIS,
        "Referer": f"{BIS}/",
        "Accept": "*/*",
        "User-Agent": UA,
    }
    if extra_headers is not None:
        headers = {**headers, **extra_headers}
    url = f"{COVEO}/rest/organizations/{COVEO_ORG}/machinelearning/streaming/{gqa_id}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            buf = b""
            n_text = n_cite = 0
            answer_generated = False
            while True:
                chunk = r.read(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n\n" in buf:
                    raw_evt, buf = buf.split(b"\n\n", 1)
                    for line in raw_evt.decode("utf-8", "replace").splitlines():
                        if line.startswith("data:"):
                            try:
                                msg = json.loads(line[5:].strip())
                            except Exception:
                                continue
                            pt = msg.get("payloadType")
                            if pt == "genqa.messageType":
                                n_text += 1
                            elif pt == "genqa.citationsType":
                                n_cite += 1
                            elif pt == "genqa.endOfStreamType":
                                payload = msg.get("payload")
                                if isinstance(payload, str):
                                    try:
                                        payload = json.loads(payload)
                                    except Exception:
                                        payload = {}
                                answer_generated = bool((payload or {}).get("answerGenerated"))
            return (r.status, answer_generated, n_text, n_cite, None)
    except urllib.error.HTTPError as e:
        return (e.code, False, 0, 0, e.read()[:120].decode("utf-8", "replace"))
    except Exception as e:
        return (-1, False, 0, 0, str(e)[:120])


def print_row(label, result):
    print(f"  {label:50s} -> {result}")


# ---------------------------------------------------------------------------
# Test suites
# ---------------------------------------------------------------------------

def test_session_token():
    print("\n[1] /public/api/token?category=refresh")
    base = f"{BIS}/public/api/token"

    cases = [
        ("baseline ?category=refresh + Origin + Referer", "GET", f"{base}?category=refresh", baseline_token_headers()),
        ("only User-Agent (no Accept/Origin/Referer)",     "GET", f"{base}?category=refresh", {}),
        ("no ?category query param",                       "GET", base, baseline_token_headers()),
        ("?category=bogus",                                "GET", f"{base}?category=bogus", baseline_token_headers()),
        ("?category=secured",                              "GET", f"{base}?category=secured", baseline_token_headers()),
        ("Origin removed, Referer removed",                "GET", f"{base}?category=refresh", {"Accept": "application/json"}),
        ("POST instead of GET",                            "POST", f"{base}?category=refresh", baseline_token_headers()),
    ]
    for label, method, url, headers in cases:
        code, _, body = http(method, url, headers)
        ok = "token-len=%d" % len(json.loads(body).get("token", "")) if code == 200 and body.startswith(b"{") else f"body={body[:80]!r}"
        print_row(label, f"HTTP {code}  {ok}")


def test_coveo_token():
    print("\n[2] /public/api/v2/coveoSearchToken")
    sess = get_session_jwt()
    url = f"{BIS}/public/api/v2/coveoSearchToken"

    base = baseline_coveo_token_headers(sess)

    def variant(label, mutate):
        h = copy.deepcopy(base)
        mutate(h)
        code, _, body = http("GET", url, h)
        info = ""
        if code == 200 and body.startswith(b"{"):
            j = json.loads(body)
            info = f"token-len={len(j.get('coveoSearchToken',''))}"
        else:
            info = f"body={body[:120]!r}"
        print_row(label, f"HTTP {code}  {info}")

    variant("baseline (all x-dsx-* + secured-session)", lambda h: None)
    variant("only x-dsx-secured-session (drop other x-dsx-*)",
            lambda h: [h.pop(k) for k in list(h) if k.startswith("x-dsx-") and k != "x-dsx-secured-session"])
    variant("drop x-dsx-secured-session entirely",
            lambda h: h.pop("x-dsx-secured-session", None))
    variant("drop x-dsx-system-identifier",
            lambda h: h.pop("x-dsx-system-identifier", None))
    variant("drop x-dsx-system-role",
            lambda h: h.pop("x-dsx-system-role", None))
    variant("drop x-dsx-app-name",
            lambda h: h.pop("x-dsx-app-name", None))
    variant("drop x-dsx-ach-component",
            lambda h: h.pop("x-dsx-ach-component", None))
    variant("drop x-dsx-product-support-ach",
            lambda h: h.pop("x-dsx-product-support-ach", None))
    variant("drop x-dsx-parent-host",
            lambda h: h.pop("x-dsx-parent-host", None))
    variant("drop ALL empty x-dsx-* placeholders",
            lambda h: [h.pop(k) for k in list(h) if k.startswith("x-dsx-") and h[k] == ""])
    variant("drop Origin + Referer",
            lambda h: [h.pop(k, None) for k in ("Origin", "Referer")])
    variant("bogus x-dsx-secured-session",
            lambda h: h.__setitem__("x-dsx-secured-session", "not-a-real-jwt"))
    variant("only Authorization-less GET (minimal: just Accept)",
            lambda h: [h.pop(k) for k in list(h) if k != "Accept"])


def test_search():
    print("\n[3] POST coveo.com/rest/search/v2  (Coveo search)")
    sess = get_session_jwt()
    coveo = get_coveo_token(sess)
    url = f"{COVEO}/rest/search/v2?organizationId={COVEO_ORG}"
    base_headers = {
        "Authorization": f"Bearer {coveo}",
        "Origin": BIS,
        "Referer": f"{BIS}/",
        "Accept": "*/*",
    }

    def variant(label, mutate=lambda b: None, url_override=None, headers_override=None, replace_body=None):
        body = replace_body if replace_body is not None else baseline_search_body()
        if replace_body is None:
            mutate(body)
        code, _, raw = http("POST", url_override or url, headers_override or base_headers, body)
        print_row(label, search_summary(code, raw))

    # Body field tests
    variant("baseline (full body)")
    variant("minimal body: {q, context, searchHub, ml*}",
            lambda b: [b.pop(k, None) for k in ("locale", "debug", "tab", "referrer", "timezone",
                                                "actionsHistory", "fieldsToInclude", "enableQuerySyntax",
                                                "sortCriteria", "firstResult")])
    variant("absolute minimum: {q}",
            replace_body={"q": "approval workflow"})
    variant("only {q, searchHub}",
            replace_body={"q": "approval workflow", "searchHub": "Built-In-Support"})
    variant("only {q, searchHub, pipelineRuleParameters} (try AI answer w/o context)",
            replace_body={
                "q": "approval workflow",
                "searchHub": "Built-In-Support",
                "pipelineRuleParameters": {"mlGenerativeQuestionAnswering": {"responseFormat": {"contentFormat": ["text/markdown"]}}},
            })
    variant("drop searchHub",
            lambda b: b.pop("searchHub", None))
    variant("searchHub='default'",
            lambda b: b.__setitem__("searchHub", "default"))
    variant("drop context entirely",
            lambda b: b.pop("context", None))
    variant("drop context.PPMSIDs",
            lambda b: b["context"].pop("PPMSIDs", None))
    variant("drop pipelineRuleParameters (no AI answer expected)",
            lambda b: b.pop("pipelineRuleParameters", None))
    variant("drop mlParameters",
            lambda b: b.pop("mlParameters", None))
    variant("drop fieldsToInclude",
            lambda b: b.pop("fieldsToInclude", None))
    variant("numberOfResults=0",
            lambda b: b.__setitem__("numberOfResults", 0))
    variant("numberOfResults=50",
            lambda b: b.__setitem__("numberOfResults", 50))
    variant("numberOfResults=500",
            lambda b: b.__setitem__("numberOfResults", 500))
    variant("q empty string",
            lambda b: b.__setitem__("q", ""))
    variant("q is one word: 'workflow'",
            lambda b: b.__setitem__("q", "workflow"))

    # URL/header tests
    print("  -- URL/header variants --")
    variant("no organizationId query param",
            url_override=f"{COVEO}/rest/search/v2")
    variant("wrong organizationId",
            url_override=f"{COVEO}/rest/search/v2?organizationId=wrong-org")
    variant("no Authorization header",
            headers_override={k: v for k, v in base_headers.items() if k != "Authorization"})
    variant("no Origin/Referer",
            headers_override={k: v for k, v in base_headers.items() if k not in ("Origin", "Referer")})
    variant("bogus bearer",
            headers_override={**base_headers, "Authorization": "Bearer not-a-real-token"})


def test_streaming():
    print("\n[4] GET .../machinelearning/streaming/<id>")
    sess = get_session_jwt()
    coveo = get_coveo_token(sess)

    # Get a fresh ID
    code, _, raw = http("POST", f"{COVEO}/rest/search/v2?organizationId={COVEO_ORG}",
                        {"Authorization": f"Bearer {coveo}", "Origin": BIS, "Referer": f"{BIS}/", "Accept": "*/*"},
                        baseline_search_body())
    j = json.loads(raw)
    gqa_id = j["extendedResults"]["generativeQuestionAnsweringId"]
    print(f"  (fresh gqa_id = {gqa_id})")

    cases = [
        ("baseline GET with Bearer", {}, gqa_id),
        ("no Origin/Referer", {"Origin": None, "Referer": None}, gqa_id),
        ("no Authorization", {"Authorization": None}, gqa_id),
        ("invalid UUID format", {}, "not-a-uuid"),
        ("valid-looking but unknown UUID", {}, "11111111-2222-3333-4444-555555555555"),
    ]
    for label, hdr_overrides, the_id in cases:
        extras = {k: v for k, v in hdr_overrides.items() if v is not None}
        # delete keys by signaling with None
        delete_keys = {k for k, v in hdr_overrides.items() if v is None}
        if delete_keys:
            # rebuild header dict without those
            extras = {**extras}
            # we pass via extra_headers; fetch_stream merges over baseline; need a "delete" trick
            # simplest: do raw call here
            url = f"{COVEO}/rest/organizations/{COVEO_ORG}/machinelearning/streaming/{the_id}"
            base = {
                "Authorization": f"Bearer {coveo}",
                "Origin": BIS,
                "Referer": f"{BIS}/",
                "Accept": "*/*",
            }
            for k in delete_keys:
                base.pop(k, None)
            req = urllib.request.Request(url, headers={**base, "User-Agent": UA}, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = r.read()
                    print_row(label, f"HTTP {r.status}  body-bytes={len(body)}  (truncated){body[:60]!r}")
            except urllib.error.HTTPError as e:
                print_row(label, f"HTTP {e.code}  err={e.read()[:120]!r}")
            continue

        status, gen, nt, nc, err = fetch_stream(coveo, the_id, extras)
        if err:
            print_row(label, f"HTTP {status}  err={err!r}")
        else:
            print_row(label, f"HTTP {status}  answer_generated={gen}  text_events={nt}  citation_events={nc}")

    # Re-fetch the same ID twice (after small delay) to test idempotency / replay
    time.sleep(1)
    status, gen, nt, nc, err = fetch_stream(coveo, gqa_id)
    print_row("re-fetch SAME gqa_id (replay)", f"HTTP {status}  answer_generated={gen}  text_events={nt}  citation_events={nc}")


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    suites = sys.argv[1:] or ["session", "coveo_token", "search", "stream"]
    if "session" in suites:
        test_session_token()
    if "coveo_token" in suites:
        test_coveo_token()
    if "search" in suites:
        test_search()
    if "stream" in suites:
        test_streaming()

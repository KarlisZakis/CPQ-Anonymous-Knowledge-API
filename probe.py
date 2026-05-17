"""
Probe SAP Built-in Support (Coveo-backed) knowledge endpoint end-to-end.

Flow discovered from HAR:
  1. GET  /public/api/token?category=refresh        -> session JWT (x-dsx-secured-session)
  2. GET  /public/api/v2/coveoSearchToken           -> Coveo bearer token
  3. POST coveo.com/rest/search/v2                  -> ranked results + generativeQuestionAnsweringId
  4. GET  coveo.com/.../machinelearning/streaming/<id>  -> SSE streamed AI answer
"""
import json
import sys
import time
import uuid
import argparse
import urllib.request
import urllib.error

BIS = "https://main.live.built-in-support.cloud.sap"
COVEO_ORG = "sapamericaproductiontyfzmfz0"
COVEO = f"https://{COVEO_ORG}.org.coveo.com"

# Tenant context. These 4 values came from the HAR capture for honeywellinc-tst2.
TENANT_HOST = "honeywellinc-tst2.cpq.cloud.sap"
TENANT_ID = "743870892"
SYSTEM_ROLE = "CPQ"
ACH_COMPONENT = "CEC-SAL-CPQ"
PRODUCT_VERSION = "2605"
PPMS_ID = "73555000100800001601"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) probe/0.1"


def http(method, url, headers=None, body=None, timeout=60):
    h = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        else:
            data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def step(label):
    print(f"\n{'='*80}\n{label}\n{'='*80}")


def get_session_jwt():
    step("STEP 1: GET session JWT (/public/api/token?category=refresh)")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": BIS,
        "Referer": f"{BIS}/static/shell/index.html",
    }
    code, _, body = http("GET", f"{BIS}/public/api/token?category=refresh", headers)
    print(f"status: {code}")
    print(f"body[:200]: {body[:200]!r}")
    if code != 200:
        sys.exit(f"token fetch failed: {code}")
    return json.loads(body)["token"]


def get_coveo_token(session_jwt):
    step("STEP 2: GET Coveo bearer (/public/api/v2/coveoSearchToken)")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": BIS,
        "Referer": f"{BIS}/static/shell/index.html",
        "x-dsx-secured-session": session_jwt,
        "x-dsx-system-role": SYSTEM_ROLE,
        "x-dsx-system-identifier": f"{SYSTEM_ROLE}|{TENANT_HOST}|{TENANT_ID}",
        "x-dsx-app-name": "CPQ",
        "x-dsx-ach-component": ACH_COMPONENT,
        "x-dsx-product-support-ach": ACH_COMPONENT,
        "x-dsx-parent-host": TENANT_HOST,
        "x-dsx-fiori-app-id": "",
        "x-dsx-system-id": "",
        "x-dsx-parent-module-id": "",
        "x-dsx-parent-object-id": "",
        "x-dsx-parent-page-main-id": "",
        "x-dsx-parent-page-sub-id": "",
        "x-request-id": str(uuid.uuid4()),
    }
    code, _, body = http("GET", f"{BIS}/public/api/v2/coveoSearchToken", headers)
    print(f"status: {code}")
    if code != 200:
        print(body[:500])
        sys.exit(f"coveoSearchToken fetch failed: {code}")
    j = json.loads(body)
    print(f"clientId: {j.get('clientId')}")
    print(f"sessionId: {j.get('sessionId')[:20]}...")
    print(f"token[:60]: {j['coveoSearchToken'][:60]}...")
    return j["coveoSearchToken"], j


def coveo_search(coveo_jwt, question):
    step(f"STEP 3: POST Coveo search/v2  q={question!r}")
    headers = {
        "Authorization": f"Bearer {coveo_jwt}",
        "Content-Type": "application/json",
        "Accept": "*/*",
        "Origin": BIS,
        "Referer": f"{BIS}/",
    }
    body = {
        "locale": "en",
        "debug": False,
        "tab": "default",
        "referrer": "default",
        "timezone": "UTC",
        "actionsHistory": [],
        "context": {
            "productName": PRODUCT_VERSION,
            "bisProductName": PRODUCT_VERSION,
            "appName": "CPQ",
            "achComponent": ACH_COMPONENT,
            "language": "en",
            "leadingPpmsid": PPMS_ID,
            "PPMSIDs": [PPMS_ID],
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
        "q": question,
        "enableQuerySyntax": False,
        "searchHub": "Built-In-Support",
        "sortCriteria": "relevancy",
        "numberOfResults": 10,
        "firstResult": 0,
        "pipelineRuleParameters": {
            "mlGenerativeQuestionAnswering": {
                "responseFormat": {"contentFormat": ["text/markdown"]},
                "citationsFieldToInclude": [
                    "mh_product", "documenttype", "mh_alt_url",
                    "mh_category", "mh_id", "mh_app_component",
                    "mh_preview_url", "date", "author",
                ],
            }
        },
        "mlParameters": {"filters": {"c_context_bisProductName": PRODUCT_VERSION}},
    }
    url = f"{COVEO}/rest/search/v2?organizationId={COVEO_ORG}"
    code, _, raw = http("POST", url, headers, body)
    print(f"status: {code}")
    if code != 200:
        print(raw[:600])
        sys.exit(f"search failed: {code}")
    j = json.loads(raw)
    print(f"totalCount: {j.get('totalCount')}  pipeline: {j.get('pipeline')}")
    print(f"searchUid: {j.get('searchUid')}")
    gqa = j.get("extendedResults", {}).get("generativeQuestionAnsweringId")
    print(f"generativeQuestionAnsweringId: {gqa}")
    print("\nTop 5 results:")
    for r in j.get("results", [])[:5]:
        print(f"  - {r.get('percentScore'):.0f}% | {r.get('title')}")
        print(f"      {r.get('clickUri')}")
    return j, gqa


def stream_answer(coveo_jwt, gqa_id):
    step(f"STEP 4: GET ML streaming /machinelearning/streaming/{gqa_id}")
    headers = {
        "Authorization": f"Bearer {coveo_jwt}",
        "Accept": "*/*",
        "Origin": BIS,
        "Referer": f"{BIS}/",
    }
    url = f"{COVEO}/rest/organizations/{COVEO_ORG}/machinelearning/streaming/{gqa_id}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, **headers}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            print(f"status: {r.status}  content-type: {r.headers.get('content-type')}")
            buf = b""
            events = []
            t0 = time.time()
            while True:
                chunk = r.read(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n\n" in buf:
                    raw_evt, buf = buf.split(b"\n\n", 1)
                    evt = parse_sse(raw_evt.decode("utf-8", "replace"))
                    if evt:
                        events.append(evt)
                        elapsed = time.time() - t0
                        ev_type = evt.get("event") or "message"
                        data = evt.get("data", "")
                        if len(data) > 200:
                            data = data[:200] + "...(+" + str(len(data) - 200) + " bytes)"
                        print(f"  [{elapsed:5.2f}s] event={ev_type}: {data}")
            return events
    except urllib.error.HTTPError as e:
        print(f"HTTPError {e.code}: {e.read()[:300]}")
        return []


def parse_sse(block):
    out = {}
    for line in block.splitlines():
        if not line or line.startswith(":"):
            continue
        if ":" in line:
            k, _, v = line.partition(":")
            v = v[1:] if v.startswith(" ") else v
            out[k] = (out.get(k, "") + v) if k == "data" and "data" in out else v
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?", default="document generation in cpq")
    args = ap.parse_args()

    sess = get_session_jwt()
    coveo_tok, _ = get_coveo_token(sess)
    search, gqa = coveo_search(coveo_tok, args.query)
    if gqa:
        stream_answer(coveo_tok, gqa)
    else:
        print("No generativeQuestionAnsweringId in search response — no AI answer to stream.")

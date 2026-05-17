"""
Client for SAP Built-in Support (Coveo-backed) anonymous knowledge endpoint.

4-step flow (no SAP login required, anonymous-tier public docs only):
  1. GET  built-in-support.cloud.sap/public/api/token?category=refresh
  2. GET  built-in-support.cloud.sap/public/api/v2/coveoSearchToken
  3. POST <coveo-org>.org.coveo.com/rest/search/v2
  4. GET  <coveo-org>.org.coveo.com/.../machinelearning/streaming/<id>
"""
import base64
import json
import threading
import time
import uuid
import urllib.error
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Optional

BIS = "https://main.live.built-in-support.cloud.sap"
COVEO_ORG = "sapamericaproductiontyfzmfz0"
COVEO = f"https://{COVEO_ORG}.org.coveo.com"

UA = "sap-kb-mcp/0.1"

DEFAULTS = {
    # Tenant identifiers default to empty. SAP/Coveo doesn't require them, but
    # if they ARE set we forward them as analytics hints (`x-dsx-system-identifier`
    # and `x-dsx-parent-host`). Leave empty for fully anonymous calls.
    "tenant_host": "",
    "tenant_id": "",
    # SAP product scoping — shared by every customer of that product, not
    # customer-specific. Defaults target SAP CPQ.
    "system_role": "CPQ",
    "ach_component": "CEC-SAL-CPQ",
    "app_name": "CPQ",
    "product_version": "2605",
    "ppms_id": "73555000100800001601",
}


@dataclass
class SAPCitation:
    title: str
    url: str


@dataclass
class SAPSource:
    title: str
    url: str
    score: float
    excerpt: str
    document_type: str


@dataclass
class SAPKBResult:
    question: str
    answer_markdown: Optional[str]
    answer_generated: bool
    sources: list[SAPSource]
    citations: list[SAPCitation]
    decline_reason: Optional[str]


class SAPKBClient:
    def __init__(self, cache_size: int = 128, cache_ttl_seconds: int = 3600,
                 **overrides: Optional[str]):
        cfg = {**DEFAULTS, **{k: v for k, v in overrides.items() if v}}
        self.tenant_host = cfg["tenant_host"]
        self.tenant_id = cfg["tenant_id"]
        self.system_role = cfg["system_role"]
        self.ach_component = cfg["ach_component"]
        self.app_name = cfg["app_name"]
        self.product_version = cfg["product_version"]
        self.ppms_id = cfg["ppms_id"]

        self._session_jwt: Optional[str] = None
        self._coveo_token: Optional[str] = None
        self._coveo_token_exp: float = 0.0

        # LRU+TTL cache for query results. Keyed by (question, max_sources, mode).
        # An agent asking the same thing twice (or rephrasing identically) is
        # common; this saves a 5-second round-trip and avoids burning the API
        # quota. TTL keeps results from going stale across long sessions.
        self._cache_size = cache_size
        self._cache_ttl = cache_ttl_seconds
        self._cache: "OrderedDict[tuple, tuple[float, Any]]" = OrderedDict()
        self._cache_lock = threading.Lock()

    def _cache_get(self, key: tuple) -> Optional[Any]:
        with self._cache_lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            stored_at, value = entry
            if time.time() - stored_at > self._cache_ttl:
                self._cache.pop(key, None)
                return None
            self._cache.move_to_end(key)
            return value

    def _cache_put(self, key: tuple, value: Any) -> None:
        with self._cache_lock:
            self._cache[key] = (time.time(), value)
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)

    @staticmethod
    def _http(method: str, url: str, headers: Optional[dict] = None,
              body: Any = None, timeout: int = 60) -> tuple[int, dict, bytes]:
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
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def _refresh_session_jwt(self) -> None:
        code, _, body = self._http("GET", f"{BIS}/public/api/token?category=refresh", {
            "Accept": "application/json",
            "Origin": BIS,
            "Referer": f"{BIS}/static/shell/index.html",
        })
        if code != 200:
            raise RuntimeError(f"session token fetch failed (HTTP {code}): {body[:300]!r}")
        self._session_jwt = json.loads(body)["token"]

    def _refresh_coveo_token(self) -> None:
        if not self._session_jwt:
            self._refresh_session_jwt()
        # Per endpoint_tests.py: only `x-dsx-secured-session` matters for the
        # 401-vs-200 outcome (and even it is only checked for malformed JWTs).
        # Tenant identifiers (`x-dsx-system-identifier`, `x-dsx-parent-host`)
        # are emitted ONLY if the caller explicitly configured them — by
        # default we omit them so we don't leak the customer's tenant URL.
        headers = {
            "Accept": "application/json",
            "x-dsx-secured-session": self._session_jwt or "",
            "x-dsx-system-role": self.system_role,
            "x-dsx-app-name": self.app_name,
            "x-dsx-ach-component": self.ach_component,
            "x-request-id": str(uuid.uuid4()),
        }
        if self.tenant_host and self.tenant_id:
            headers["x-dsx-system-identifier"] = (
                f"{self.system_role}|{self.tenant_host}|{self.tenant_id}"
            )
        if self.tenant_host:
            headers["x-dsx-parent-host"] = self.tenant_host
        code, _, body = self._http("GET", f"{BIS}/public/api/v2/coveoSearchToken", headers)
        if code == 401:
            self._refresh_session_jwt()
            headers["x-dsx-secured-session"] = self._session_jwt or ""
            code, _, body = self._http("GET", f"{BIS}/public/api/v2/coveoSearchToken", headers)
        if code != 200:
            raise RuntimeError(f"coveo token fetch failed (HTTP {code}): {body[:300]!r}")
        j = json.loads(body)
        self._coveo_token = j["coveoSearchToken"]
        try:
            payload = self._coveo_token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            self._coveo_token_exp = float(claims.get("exp", time.time() + 3600))
        except Exception:
            self._coveo_token_exp = time.time() + 3600

    def _ensure_token(self) -> None:
        if self._coveo_token and self._coveo_token_exp - time.time() > 60:
            return
        self._refresh_coveo_token()

    def _coveo_search(self, question: str, max_results: int,
                      include_ai_answer: bool = True) -> dict:
        self._ensure_token()
        headers = {"Authorization": f"Bearer {self._coveo_token}", "Accept": "*/*"}
        # Body trimmed to what endpoint_tests.py shows actually matters:
        #   - q + searchHub are the only HARD requirements
        #   - context governs BiS-pipeline relevance (drop it and results swing wildly)
        #   - pipelineRuleParameters is needed for text/markdown formatting
        # Everything else (locale, tab, referrer, timezone, actionsHistory,
        # fieldsToInclude, sortCriteria, debug, facets) was verified optional.
        body: dict[str, Any] = {
            "q": question,
            "searchHub": "Built-In-Support",
            "numberOfResults": max_results,
            "context": {
                "productName": self.product_version,
                "bisProductName": self.product_version,
                "appName": self.app_name,
                "achComponent": self.ach_component,
                "language": "en",
                "leadingPpmsid": self.ppms_id,
                "PPMSIDs": [self.ppms_id],
                "userType": "anonymous",
                "userRole": "Anonymous",
                "journeyId": str(uuid.uuid4()),
            },
        }
        if include_ai_answer:
            body["pipelineRuleParameters"] = {
                "mlGenerativeQuestionAnswering": {
                    "responseFormat": {"contentFormat": ["text/markdown"]},
                    "citationsFieldToInclude": [
                        "mh_product", "documenttype", "mh_alt_url", "mh_category",
                    ],
                }
            }
        url = f"{COVEO}/rest/search/v2?organizationId={COVEO_ORG}"
        code, _, raw = self._http("POST", url, headers, body)
        if code == 401:
            self._refresh_coveo_token()
            headers["Authorization"] = f"Bearer {self._coveo_token}"
            code, _, raw = self._http("POST", url, headers, body)
        if code != 200:
            raise RuntimeError(f"search failed (HTTP {code}): {raw[:400]!r}")
        return json.loads(raw)

    def _stream_answer(self, gqa_id: str) -> tuple[str, list[SAPCitation], bool]:
        self._ensure_token()
        headers = {
            "Authorization": f"Bearer {self._coveo_token}",
            "Origin": BIS,
            "Referer": f"{BIS}/",
            "Accept": "*/*",
            "User-Agent": UA,
        }
        url = f"{COVEO}/rest/organizations/{COVEO_ORG}/machinelearning/streaming/{gqa_id}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        text_parts: list[str] = []
        citations: list[SAPCitation] = []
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
                    evt = self._parse_sse(raw_evt.decode("utf-8", "replace"))
                    if not evt or "data" not in evt:
                        continue
                    try:
                        msg = json.loads(evt["data"])
                    except json.JSONDecodeError:
                        continue
                    ptype = msg.get("payloadType")
                    payload = msg.get("payload")
                    if isinstance(payload, str):
                        try:
                            payload = json.loads(payload)
                        except json.JSONDecodeError:
                            pass
                    if ptype == "genqa.messageType" and isinstance(payload, dict):
                        text_parts.append(payload.get("textDelta", ""))
                    elif ptype == "genqa.citationsType" and isinstance(payload, dict):
                        for c in payload.get("citations", []) or []:
                            citations.append(SAPCitation(
                                title=c.get("title", ""),
                                url=c.get("clickUri") or c.get("uri") or "",
                            ))
                    elif ptype == "genqa.endOfStreamType" and isinstance(payload, dict):
                        answer_generated = bool(payload.get("answerGenerated"))
        return "".join(text_parts).strip(), citations, answer_generated

    @staticmethod
    def _parse_sse(block: str) -> dict:
        out: dict = {}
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

    def query(self, question: str, max_sources: int = 10,
              search_only: bool = False) -> SAPKBResult:
        """Run a knowledge query.

        Args:
            question: The user's natural-language question.
            max_sources: How many ranked source docs to include (1-50).
            search_only: If True, skip the ~5s SSE streaming step and return
                source documents only. Use for fast "is there a doc on X?"
                lookups (~250ms instead of ~5s).
        """
        cache_key = (question, max_sources, "search" if search_only else "full")
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        search = self._coveo_search(question, max_results=max_sources,
                                    include_ai_answer=not search_only)
        sources: list[SAPSource] = []
        for r in search.get("results", []):
            raw = r.get("raw") or {}
            sources.append(SAPSource(
                title=r.get("title", ""),
                url=r.get("clickUri") or r.get("uri") or "",
                score=float(r.get("percentScore", 0.0)),
                excerpt=(r.get("excerpt") or "").strip(),
                document_type=raw.get("documenttype", ""),
            ))
        gqa_id = (search.get("extendedResults") or {}).get("generativeQuestionAnsweringId")
        answer: Optional[str] = None
        citations: list[SAPCitation] = []
        answer_generated = False
        decline_reason: Optional[str] = None
        if search_only:
            decline_reason = "search_only_mode"
        elif gqa_id:
            try:
                text, citations, answer_generated = self._stream_answer(gqa_id)
                if answer_generated and text:
                    answer = text
                else:
                    decline_reason = "off_topic"
            except Exception as e:
                decline_reason = f"stream_error: {e}"
        else:
            decline_reason = "too_vague"
        result = SAPKBResult(
            question=question,
            answer_markdown=answer,
            answer_generated=answer_generated,
            sources=sources,
            citations=citations,
            decline_reason=decline_reason,
        )
        self._cache_put(cache_key, result)
        return result

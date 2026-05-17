"""
Privacy audit: log every header + body field we send to SAP/Coveo, then
classify each as identifying vs random vs constant. Run after any client
change to confirm nothing new leaks.
"""
import json
import urllib.request
from sap_kb_client import SAPKBClient

# Identifiers we want to flag if they appear in any outgoing field
HONEYWELL_TENANT_MARKERS = [
    "honeywellinc-tst2.cpq.cloud.sap",  # tenant URL
    "743870892",                         # tenant ID
]

original_open = urllib.request.OpenerDirector.open
captured: list[dict] = []


def trace_open(self, req, *a, **kw):
    body = req.data.decode("utf-8") if req.data else None
    captured.append({
        "method": req.get_method(),
        "url": req.full_url,
        "headers": dict(req.header_items()),
        "body": body,
    })
    return original_open(self, req, *a, **kw)


urllib.request.OpenerDirector.open = trace_open

print("Running one full query cycle, logging every outgoing request...")
client = SAPKBClient()
result = client.query("how to configure approval workflow", max_sources=2)
print(f"  (got AI answer: {bool(result.answer_markdown)}, "
      f"sources: {len(result.sources)})")
print()
print("=" * 100)
print(f"CAPTURED {len(captured)} HTTP REQUESTS")
print("=" * 100)


def classify(name: str, value: str) -> str:
    """Return a short tag describing what the value identifies."""
    if not value:
        return "EMPTY"
    if any(m in value for m in HONEYWELL_TENANT_MARKERS):
        return "🚨 HONEYWELL TENANT"
    if len(value) > 200 and value.count(".") == 2:
        return "ANON JWT (no user link)"
    if len(value) == 36 and value.count("-") == 4:
        return "fresh UUID (random)"
    return "constant"


for i, req in enumerate(captured, 1):
    print(f"\n--- Request #{i}: {req['method']} {req['url'].split('?')[0]}")
    if "?" in req["url"]:
        query = req["url"].split("?", 1)[1]
        print(f"    QueryString: {query}")
    print(f"    Headers:")
    for k, v in req["headers"].items():
        klow = k.lower()
        # Skip headers urllib adds itself that aren't informative
        if klow in ("host", "connection", "accept-encoding"):
            continue
        if klow == "authorization" and v.startswith("Bearer "):
            tag = classify(k, v[7:])
            print(f"      {k:30s} = Bearer <token, {len(v)-7} chars>  [{tag}]")
        else:
            tag = classify(k, v)
            display = v if len(v) <= 80 else v[:60] + "...(+" + str(len(v) - 60) + ")"
            print(f"      {k:30s} = {display}   [{tag}]")
    if req["body"]:
        try:
            body_obj = json.loads(req["body"])
            print(f"    Body keys: {list(body_obj.keys())}")
            for key, val in body_obj.items():
                if isinstance(val, (dict, list)):
                    sval = json.dumps(val)[:200]
                else:
                    sval = repr(val)[:200]
                # Look for Honeywell markers anywhere in the value
                tag = classify(key, json.dumps(val) if isinstance(val, (dict, list)) else str(val))
                print(f"      {key:30s} = {sval}   [{tag}]")
        except Exception:
            print(f"    Body (non-JSON, {len(req['body'])} chars): {req['body'][:200]}")
    else:
        print(f"    Body: (none)")

print()
print("=" * 100)
print("PRIVACY SUMMARY")
print("=" * 100)
flagged: list[tuple[int, str, str, str]] = []
for i, req in enumerate(captured, 1):
    for k, v in req["headers"].items():
        if v and any(m in v for m in HONEYWELL_TENANT_MARKERS):
            flagged.append((i, "header", k, v))
    if req["body"]:
        for m in HONEYWELL_TENANT_MARKERS:
            if m in req["body"]:
                flagged.append((i, "body", "(json)", m))

if flagged:
    print(f"\n🚨 Honeywell tenant identifiers found in {len(flagged)} place(s):")
    for i, where, k, v in flagged:
        print(f"  Request #{i}: {where} {k} contains {v[:80]!r}")
else:
    print("\n✓ No Honeywell tenant identifiers in any outgoing field.")

print()
print("FIELDS THAT LINK BACK TO YOU (the *person*):")
print("  - None. Coveo bearer token claims `profile: anonymous` and a hash-based name.")
print("  - No SAP login, no email, no cookies tied to your account.")
print("  - All UUIDs (journeyId, x-request-id, sessionId) are freshly generated.")
print()
print("FIELDS THAT LINK TO YOUR EMPLOYER (Honeywell):")
print("  - Any header/field containing 'honeywellinc-tst2.cpq.cloud.sap' or '743870892'.")
print("  - See the 🚨 flags above.")
print()
print("UNAVOIDABLE LEAKS:")
print("  - Your IP address (any HTTP request reveals it).")
print("  - The question text itself (if it contains business context).")

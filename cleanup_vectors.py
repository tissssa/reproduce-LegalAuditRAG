"""Clean up Qdrant: remove duplicate PDPL chunks and orphaned UNK_SESSION data."""
import urllib.request
import json

QDRANT_URL = "http://localhost:6333"
COLLECTION = "laws"

# 1. Delete the older PDPL ingestion (no source_uri)
payload_old_pdpl = {
    "filter": {
        "must": [
            {"key": "law_iri", "match": {"value": "http://example.org/legalauditor#Law_KSA_PDPL_2026"}},
            {"key": "source_uri", "match": {"value": None}},
        ]
    }
}

# 2. Delete all UNK_SESSION orphans
# First get all unique law_iris that start with UNK_SESSION
scroll_payload = {
    "limit": 200,
    "with_payload": {"include": ["law_iri"]},
    "with_vector": False,
}
data = json.dumps(scroll_payload).encode('utf-8')
req = urllib.request.Request(
    f"{QDRANT_URL}/collections/{COLLECTION}/points/scroll",
    data=data,
    headers={"Content-Type": "application/json"},
    method="POST"
)

with urllib.request.urlopen(req, timeout=10) as resp:
    result = json.loads(resp.read().decode())
    points = result.get("result", {}).get("points", [])
    
# Find all UNK_SESSION law_iris
unk_iris = set()
for p in points:
    iri = p.get("payload", {}).get("law_iri", "")
    if "UNK_SESSION" in iri:
        unk_iris.add(iri)

print(f"Found {len(unk_iris)} UNK_SESSION law_iris to delete")

# Delete each
for law_iri in sorted(unk_iris):
    payload = {
        "filter": {
            "must": [
                {"key": "law_iri", "match": {"value": law_iri}}
            ]
        }
    }
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        f"{QDRANT_URL}/collections/{COLLECTION}/points/delete",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"  Deleted {law_iri}: {resp.status}")
    except Exception as e:
        print(f"  Error deleting {law_iri}: {e}")

# 3. Delete ALL existing PDPL 2026 chunks (will re-ingest with fixed extraction)
pdpl_payload = {
    "filter": {
        "must": [
            {"key": "law_iri", "match": {"value": "http://example.org/legalauditor#Law_KSA_PDPL_2026"}}
        ]
    }
}
data = json.dumps(pdpl_payload).encode('utf-8')
req = urllib.request.Request(
    f"{QDRANT_URL}/collections/{COLLECTION}/points/delete",
    data=data,
    headers={"Content-Type": "application/json"},
    method="POST"
)
try:
    with urllib.request.urlopen(req, timeout=10) as resp:
        print(f"\nDeleted all PDPL 2026 chunks: {resp.status}")
except Exception as e:
    print(f"Error deleting PDPL 2026: {e}")

# 4. Also delete duplicate HIPAA ingestions (keep only one)
for iri in [
    "http://example.org/legalauditor#Law_US_HIPAA_US_HIPAA_HIPPA_20251227T085738Z",
    "http://example.org/legalauditor#Law_US_HIPAA_US_HIPAA_HIPPA_20251227T090851Z",
]:
    payload = {
        "filter": {
            "must": [
                {"key": "law_iri", "match": {"value": iri}}
            ]
        }
    }
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        f"{QDRANT_URL}/collections/{COLLECTION}/points/delete",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"Deleted duplicate HIPAA {iri}: {resp.status}")
    except Exception as e:
        print(f"Error: {e}")

print("\nCleanup complete! You now need to re-ingest PDPL via the web UI.")

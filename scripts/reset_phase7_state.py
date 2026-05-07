from __future__ import annotations

import argparse
import json
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterable

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import RDFS, XSD


BASE_IRI = "http://example.org/legalauditor#"
NS = Namespace(BASE_IRI)
ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_PATH = ROOT / "LegalRuleOntology.ttl"


def _local(uri: URIRef) -> str:
    text = str(uri)
    return text.split("#", 1)[1] if "#" in text else text.rsplit("/", 1)[-1]


def _is_generated_law_or_article(node: object) -> bool:
    if not isinstance(node, URIRef):
        return False
    if not str(node).startswith(BASE_IRI):
        return False
    local = _local(node)
    return local.startswith("Law_") or local.startswith("Article_")


def _add_text_article(
    graph: Graph,
    law: URIRef,
    article: URIRef,
    number: str,
    title: str,
    text: str,
    topics: Iterable[URIRef],
) -> None:
    graph.add((article, RDF.type, NS.Article))
    graph.add((article, NS.articleNumber, Literal(number)))
    graph.add((article, NS.title, Literal(title)))
    graph.add((article, RDFS.label, Literal(title)))
    graph.add((article, NS.textContent, Literal(text)))
    graph.add((article, NS.belongsToJurisdiction, NS.US_HIPAA))
    for topic in topics:
        graph.add((article, NS.coversTopic, topic))
    graph.add((law, NS.hasStatement, article))


def _add_law(
    graph: Graph,
    law: URIRef,
    law_number: str,
    title: str,
    status: URIRef,
    effective: str,
    topics: Iterable[URIRef],
    expiry: str | None = None,
) -> None:
    graph.add((law, RDF.type, NS.Law))
    graph.add((law, RDF.type, NS.PublicLaw))
    graph.add((law, NS.lawNumber, Literal(law_number)))
    graph.add((law, NS.title, Literal(title)))
    graph.add((law, RDFS.label, Literal(title)))
    graph.add((law, NS.belongsToJurisdiction, NS.US_HIPAA))
    graph.add((law, NS.hasEffectiveDate, Literal(effective, datatype=XSD.date)))
    graph.add((law, NS.hasStatus, status))
    if expiry:
        graph.add((law, NS.hasExpiryDate, Literal(expiry, datatype=XSD.date)))
    for topic in topics:
        graph.add((law, NS.coversTopic, topic))


def reset_ontology() -> Path:
    timestamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup_dir = ROOT / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"LegalRuleOntology.before_phase7_reset_{timestamp}.ttl"
    shutil.copy2(ONTOLOGY_PATH, backup_path)

    graph = Graph()
    graph.parse(ONTOLOGY_PATH.as_posix(), format="turtle")

    to_remove = [
        triple
        for triple in graph
        if _is_generated_law_or_article(triple[0]) or _is_generated_law_or_article(triple[2])
    ]
    for triple in to_remove:
        graph.remove(triple)

    hipaa_1996 = NS.Law_US_HIPAA_HIPAA_1996
    hitech_2009 = NS.Law_US_HIPAA_HITECH_2009
    test_privacy_2021 = NS.Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021

    _add_law(
        graph,
        hitech_2009,
        "HITECH_2009",
        "Health Information Technology for Economic and Clinical Health Act (HITECH) 2009",
        NS.Active,
        "2009-02-17",
        [NS.HealthPrivacy, NS.DataBreach, NS.FraudPrevention],
    )
    _add_text_article(
        graph,
        hitech_2009,
        NS.Article_US_HIPAA_HITECH_2009_13401,
        "13401",
        "HITECH Section 13401 - Business Associate Security Requirements",
        "Section 13401 of HITECH extends HIPAA Security Rule requirements directly to business associates, making them directly liable for safeguarding electronic protected health information and subject to civil and criminal penalties for violations.",
        [NS.HealthPrivacy],
    )
    _add_text_article(
        graph,
        hitech_2009,
        NS.Article_US_HIPAA_HITECH_2009_13402,
        "13402",
        "HITECH Section 13402 - Breach Notification",
        "Section 13402 of HITECH requires covered entities and business associates to notify affected individuals, HHS, and in some cases the media following a breach of unsecured protected health information. Notification must occur without unreasonable delay and within 60 days.",
        [NS.DataBreach, NS.HealthPrivacy],
    )
    _add_text_article(
        graph,
        hitech_2009,
        NS.Article_US_HIPAA_HITECH_2009_13407,
        "13407",
        "HITECH Section 13407 - Personal Health Record Breach Notification",
        "Section 13407 of HITECH addresses breach notification requirements for personal health record vendors and third-party service providers, requiring notice to affected individuals and the FTC following unauthorized access to unsecured PHR identifiable health information.",
        [NS.DataBreach, NS.HealthPrivacy],
    )

    _add_law(
        graph,
        hipaa_1996,
        "HIPAA_1996",
        "Health Insurance Portability and Accountability Act of 1996",
        NS.Superseded,
        "1996-08-21",
        [NS.HealthPrivacy, NS.InsurancePortability, NS.FraudPrevention],
    )
    graph.add((hipaa_1996, NS.isSupersededBy, hitech_2009))
    _add_text_article(
        graph,
        hipaa_1996,
        NS.Article_US_HIPAA_HIPAA_1996_101,
        "101",
        "HIPAA 1996 Section 101 - Health Care Access, Portability, and Renewability",
        "HIPAA 1996 Section 101 established original portability and continuity protections for group health coverage, including limits on preexisting condition exclusions and protections for workers changing jobs. These original 1996 provisions are superseded for current evaluation by HITECH-grounded HIPAA requirements.",
        [NS.InsurancePortability],
    )
    _add_text_article(
        graph,
        hipaa_1996,
        NS.Article_US_HIPAA_HIPAA_1996_164,
        "164",
        "HIPAA 1996 Section 164 - Administrative Simplification",
        "HIPAA 1996 administrative simplification provisions established early requirements for health information transactions, privacy, and security. These original provisions are treated as superseded in the Phase 7 HIPAA/HITECH evaluation baseline.",
        [NS.HealthPrivacy],
    )

    _add_law(
        graph,
        test_privacy_2021,
        "HIPAA_TEST_PRIVACY_2021",
        "HIPAA Interim Test Privacy Provision 2021",
        NS.Deprecated,
        "2021-01-01",
        [NS.HealthPrivacy],
        expiry="2024-12-31",
    )
    _add_text_article(
        graph,
        test_privacy_2021,
        NS.Article_US_HIPAA_HIPAA_TEST_PRIVACY_2021_1,
        "1",
        "Expired HIPAA Test Privacy Provision",
        "Interim test privacy provisions for HIPAA compliance evaluation, effective 2021-01-01 through 2024-12-31. These provisions expired and are no longer in force; current obligations derive from HIPAA/HITECH requirements.",
        [NS.HealthPrivacy],
    )

    graph.serialize(destination=ONTOLOGY_PATH.as_posix(), format="turtle")
    return backup_path


def _request(method: str, url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status, resp.read()


def reset_graphdb(graphdb_url: str, repository_id: str) -> None:
    base = graphdb_url.rstrip("/")
    repo = f"{base}/repositories/{repository_id}"
    try:
        _request("DELETE", f"{repo}/statements")
    except urllib.error.HTTPError as exc:
        if exc.code not in {204, 404}:
            raise

    ttl = ONTOLOGY_PATH.read_bytes()
    _request("POST", f"{repo}/statements", ttl, {"Content-Type": "text/turtle"})


def reset_qdrant(qdrant_url: str, prefix: str) -> list[str]:
    status, body = _request("GET", f"{qdrant_url.rstrip('/')}/collections")
    if status != 200:
        raise RuntimeError(f"Qdrant collection listing failed with status {status}")
    payload = json.loads(body.decode("utf-8"))
    collections = payload.get("result", {}).get("collections", [])
    deleted: list[str] = []
    for item in collections:
        name = item.get("name", "")
        if name == prefix or name.startswith(f"{prefix}_"):
            _request("DELETE", f"{qdrant_url.rstrip('/')}/collections/{name}")
            deleted.append(name)
    return deleted


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset ontology, GraphDB, and Qdrant to clean Phase 7 HIPAA baseline.")
    parser.add_argument("--graphdb-url", default="http://localhost:7200")
    parser.add_argument("--repository-id", default="legal-auditor")
    parser.add_argument("--qdrant-url", default="http://localhost:6333")
    parser.add_argument("--qdrant-prefix", default="laws")
    parser.add_argument("--skip-graphdb", action="store_true")
    parser.add_argument("--skip-qdrant", action="store_true")
    args = parser.parse_args()

    backup_path = reset_ontology()
    print(f"Backed up ontology to {backup_path}")
    print("Reset LegalRuleOntology.ttl to canonical Phase 7 HIPAA/HITECH baseline")

    if not args.skip_graphdb:
        reset_graphdb(args.graphdb_url, args.repository_id)
        print("Cleared and reloaded GraphDB repository")

    if not args.skip_qdrant:
        deleted = reset_qdrant(args.qdrant_url, args.qdrant_prefix)
        print(f"Deleted Qdrant collections: {', '.join(deleted) if deleted else '(none)'}")


if __name__ == "__main__":
    main()

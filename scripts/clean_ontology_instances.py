from __future__ import annotations

import shutil
import time
from pathlib import Path

from rdflib import Graph, URIRef


BASE_IRI = "http://example.org/legalauditor#"
ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_PATH = ROOT / "LegalRuleOntology.ttl"


def _local_name(node: object) -> str:
    text = str(node)
    return text.split("#", 1)[1] if "#" in text else text.rsplit("/", 1)[-1]


def _is_generated_law_or_article(node: object) -> bool:
    if not isinstance(node, URIRef):
        return False
    if not str(node).startswith(BASE_IRI):
        return False
    local = _local_name(node)
    return local.startswith("Law_") or local.startswith("Article_")


def main() -> None:
    timestamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup_dir = ROOT / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"LegalRuleOntology.before_instance_clean_{timestamp}.ttl"
    shutil.copy2(ONTOLOGY_PATH, backup_path)

    graph = Graph()
    graph.parse(ONTOLOGY_PATH.as_posix(), format="turtle")

    before = len(graph)
    to_remove = [
        triple
        for triple in graph
        if _is_generated_law_or_article(triple[0])
        or _is_generated_law_or_article(triple[2])
    ]
    for triple in to_remove:
        graph.remove(triple)

    graph.serialize(destination=ONTOLOGY_PATH.as_posix(), format="turtle")
    after = len(graph)

    print(f"Backed up ontology to {backup_path}")
    print(f"Removed {before - after} generated law/article triples")
    print(f"Remaining triples: {after}")


if __name__ == "__main__":
    main()

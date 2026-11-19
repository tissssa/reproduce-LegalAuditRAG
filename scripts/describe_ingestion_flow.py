"""
Utility script to print the canonical ingestion flow configuration.

This is used by `run.sh` to verify that the end-to-end ingestion path is
configured correctly:

Web GUI → Gateway → Ingestion Service → Ontology file → GraphDB → Reasoner.
"""

from __future__ import annotations

import json

from services.common.ingestion_config import get_ingestion_config
from services.common.ontology_indexer import extract_article_chunks_from_ontology


def main() -> None:
    cfg = get_ingestion_config()
    print("==> Ingestion flow configuration")
    print(json.dumps(cfg.as_dict(), indent=2, sort_keys=True))

    try:
        articles = extract_article_chunks_from_ontology(cfg.ontology_file)
        print(f"\n==> Ontology contains {len(articles)} articles with textContent")
    except Exception as exc:
        print(f"\n==> Failed to parse ontology for article summary: {exc}")


if __name__ == "__main__":
    main()

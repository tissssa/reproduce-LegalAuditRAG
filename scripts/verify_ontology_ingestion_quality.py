from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from rdflib import Graph, Namespace, RDF, RDFS


BASE_IRI = "http://example.org/legalauditor#"
ONTO = Namespace(BASE_IRI)

EXPECTED = {
    "GDPR": {"5", "6", "9", "15", "28", "32", "33", "34"},
    "HITECH": {"13401", "13402", "13404", "13405", "13407", "13410", "13421", "13424"},
    "HIPAA": {"164.308", "164.310", "164.312", "164.314", "164.316", "164.502", "164.524", "164.528"},
}


def _literal(g: Graph, subject, predicate) -> str:
    value = g.value(subject, predicate)
    return str(value) if value is not None else ""


def verify(path: Path, *, require_hipaa_cfr: bool) -> list[str]:
    g = Graph()
    g.parse(path.as_posix(), format="turtle")
    errors: list[str] = []

    if (ONTO.Article, RDFS.subClassOf, ONTO.Law) in g:
        errors.append(":Article must not be a subclass of :Law.")
    if (ONTO.Article, RDFS.subClassOf, ONTO.LegalStatement) not in g:
        errors.append(":Article should be a subclass of :LegalStatement.")

    seen_by_family: dict[str, set[str]] = {"GDPR": set(), "HITECH": set(), "HIPAA": set()}
    for article in g.subjects(RDF.type, ONTO.Article):
        number = _literal(g, article, ONTO.hasArticleOrSectionNumber) or _literal(g, article, ONTO.articleNumber)
        family = _literal(g, article, ONTO.hasLawFamily)
        citation = _literal(g, article, ONTO.hasCanonicalCitation)

        if re.fullmatch(r"[A-Za-z]", number or ""):
            errors.append(f"Malformed one-letter article number: {article} -> {number}")
        if family == "HITECH":
            if citation.startswith("45 CFR"):
                errors.append(f"HITECH article has fake CFR citation: {article} -> {citation}")
            if re.match(r"^(?:140|13[0-3]\d\d|1341[2-9]|1342[5-9])", number or ""):
                errors.append(f"HITECH article outside privacy/security scope: {article} -> {number}")
        if family == "HIPAA":
            if citation.startswith("45 CFR") and not re.match(r"^45 CFR 164\.\d{3}", citation):
                errors.append(f"HIPAA public-law section has fake CFR citation: {article} -> {citation}")
        if family in seen_by_family and number:
            seen_by_family[family].add(re.sub(r"\([^)]+\)$", "", number))

    for family in ("GDPR", "HITECH"):
        missing = EXPECTED[family] - seen_by_family[family]
        if missing:
            errors.append(f"Missing expected {family} provisions: {', '.join(sorted(missing))}")
    if require_hipaa_cfr:
        missing = EXPECTED["HIPAA"] - seen_by_family["HIPAA"]
        if missing:
            errors.append(f"Missing expected active HIPAA CFR provisions: {', '.join(sorted(missing))}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ontology ingestion quality for publication eval.")
    parser.add_argument("--ontology", default="LegalRuleOntology.ttl")
    parser.add_argument("--require-hipaa-cfr", action="store_true")
    args = parser.parse_args()

    errors = verify(Path(args.ontology), require_hipaa_cfr=args.require_hipaa_cfr)
    if errors:
        print("Ontology ingestion quality check failed:")
        for error in errors:
            print(f"- {error}")
        return 1
    print("Ontology ingestion quality check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Validate stable ontology metadata and runtime compatibility invariants."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ONTOLOGY = PROJECT_ROOT / "LegalRuleOntology.ttl"
EX = Namespace("http://example.org/legalauditor#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")

EXPECTED_IMPORTS = {
    URIRef("http://data.europa.eu/eli/ontology"),
    URIRef("http://www.estrellaproject.org/lkif-core/lkif-core.owl"),
}
RUNTIME_TERMS = {
    EX.belongsToJurisdiction,
    EX.coversTopic,
    EX.hasCanonicalCitation,
    EX.hasJurisdiction,
    EX.hasLifecycleStatus,
    EX.hasStatement,
    EX.hasStatus,
    EX.textContent,
    EX.title,
}


def _has_english_literal(graph: Graph, subject: URIRef, predicate: URIRef) -> bool:
    return any(
        isinstance(value, Literal) and value.language == "en"
        for value in graph.objects(subject, predicate)
    )


def validate_ontology(path: Path = DEFAULT_ONTOLOGY) -> list[str]:
    graph = Graph().parse(path, format="turtle")
    errors: list[str] = []

    ontology = URIRef("http://example.org/legalauditor")
    if (ontology, DCTERMS.license, URIRef("https://opensource.org/license/mit")) not in graph:
        errors.append("ontology must declare the MIT license URL")
    if set(graph.objects(ontology, OWL.imports)) != EXPECTED_IMPORTS:
        errors.append("canonical owl:imports set changed")

    declared: set[URIRef] = set()
    for entity_type in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty):
        declared.update(
            subject
            for subject in graph.subjects(RDF.type, entity_type)
            if isinstance(subject, URIRef) and str(subject).startswith(str(EX))
        )
    for entity in sorted(declared, key=str):
        if not _has_english_literal(graph, entity, RDFS.label):
            errors.append(f"missing English rdfs:label: {entity}")
        if not _has_english_literal(graph, entity, SKOS.definition):
            errors.append(f"missing English skos:definition: {entity}")

    for term in sorted(RUNTIME_TERMS, key=str):
        if not any(graph.triples((term, None, None))):
            errors.append(f"runtime-critical term is undeclared: {term}")

    for prop in (EX.title, EX.textContent):
        if (prop, RDFS.domain, EX.Law) in graph:
            errors.append(f"{prop} must not infer every titled statement to be a Law")
    if (EX.title, RDFS.subPropertyOf, DCTERMS.title) not in graph:
        errors.append("local title must remain aligned with dcterms:title")

    ontology_text = path.read_text(encoding="utf-8")
    for corrupt in ("Ð", "±", "â€”", "â€“", "�"):
        if corrupt in ontology_text:
            errors.append(f"known encoding/OCR artifact remains: {corrupt!r}")
    return errors


def validate_vendor_checksums(root: Path = PROJECT_ROOT) -> list[str]:
    checksum_file = root / "vendor" / "ontologies" / "SHA256SUMS"
    errors: list[str] = []
    for line in checksum_file.read_text(encoding="utf-8").splitlines():
        expected, filename = line.split(maxsplit=1)
        target = checksum_file.parent / filename
        if not target.is_file():
            errors.append(f"missing cached ontology: {filename}")
            continue
        # The manifest hashes canonical LF text; normalize platform checkout endings.
        actual = hashlib.sha256(target.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if actual != expected:
            errors.append(f"checksum mismatch: {filename}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    args = parser.parse_args()
    errors = validate_ontology(args.ontology) + validate_vendor_checksums()
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print("Ontology quality checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

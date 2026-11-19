from pathlib import Path

from rdflib import Graph, Namespace
from rdflib.namespace import RDF

from scripts.verify_ontology_quality import validate_ontology, validate_vendor_checksums


ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY = ROOT / "LegalRuleOntology.ttl"
EX = Namespace("http://example.org/legalauditor#")


def test_ontology_quality_contract() -> None:
    assert validate_ontology(ONTOLOGY) == []
    assert validate_vendor_checksums(ROOT) == []


def test_titled_article_is_not_asserted_as_law() -> None:
    graph = Graph().parse(ONTOLOGY, format="turtle")
    article = EX.Article_EU_GDPR_1
    assert (article, RDF.type, EX.Article) in graph
    assert (article, RDF.type, EX.Law) not in graph

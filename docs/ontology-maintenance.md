# Ontology maintenance

`LegalRuleOntology.ttl` remains the compatibility entry point used by ingestion, reasoning, indexing, and tests. Its public IRIs are stable API identifiers and must not be renamed as part of documentation cleanup.

## Annotation policy

- Give every locally declared OWL class, object property, and datatype property an English `rdfs:label` and `skos:definition`.
- Use `rdfs:comment` for operational behavior and `skos:scopeNote` for usage boundaries.
- Keep article titles in `:title`; do not duplicate the complete legal instance corpus with generated labels.
- Use `:belongsToJurisdiction`, `:coversTopic`, and `:hasStatus` as canonical object-valued relations. Their string-valued counterparts are denormalized retrieval metadata.

## Offline imports

The canonical `owl:imports` declarations are retained. `catalog-v001.xml` maps them to checked-in copies under `vendor/ontologies/` for Protégé and other XML-catalog-aware tools. The LKIF source site no longer resolves its historical import IRI, so the maintained upstream GitHub copy and all modules it imports are cached locally. ELI's SKOS dependency is cached from W3C.

The cached sources were retrieved on 2026-07-20:

- ELI ontology 1.5: `http://data.europa.eu/eli/ontology`
- LKIF Core: `https://github.com/RinkeHoekstra/lkif-core`
- SKOS: `https://www.w3.org/2009/08/skos-reference/skos.rdf`

Verify cached files against `vendor/ontologies/SHA256SUMS`. Updating a cached dependency requires reviewing its license and semantic diff, replacing the relevant files, regenerating checksums, and running the ontology quality and regression tests.

## Data cleanup and indexing

The 1.3 release corrects systematic OCR substitutions in the HIPAA/HITECH literals (`Ð` to em dash and `±` to en dash). Because these literals feed vector embeddings, deployments with an existing index must reingest the ontology or rebuild the affected vector collection.

## Modularization decision

Schema, rules, shapes, and instances remain in one compatibility file for this release. Splitting the graph would change loader and import behavior across several services and offers no runtime benefit without coordinated migration support. A future split must retain `LegalRuleOntology.ttl` as a stable importing facade and demonstrate graph-equivalent application data before adoption.

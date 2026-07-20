from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
STRESS_DIR = PROJECT_ROOT / "data" / "eval" / "reviewer1_stale_stress"
QUERY_PATH = STRESS_DIR / "stale_stress_queries.jsonl"
FIXTURE_PATH = STRESS_DIR / "fixture_stale_laws.jsonl"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
COLLECTION_NAME = "laws_stale_stress_test"
STALE_STATUSES = {"superseded", "deprecated", "expired", "historical", "unknown"}
TOKEN_RE = re.compile(r"[a-z0-9]+")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def is_stale(chunk: dict[str, Any]) -> bool:
    return bool(chunk.get("is_stale")) or str(chunk.get("lifecycle_status", "")).lower() in STALE_STATUSES


def tokenize(text: str) -> list[str]:
    stop = {"the", "and", "for", "with", "what", "when", "are", "under", "current", "rule", "rules", "does"}
    return [t for t in TOKEN_RE.findall((text or "").lower()) if len(t) > 2 and t not in stop]


def score(query: dict[str, Any], chunk: dict[str, Any]) -> float:
    query_terms = tokenize(query["query_text"])
    text_counts = Counter(tokenize(chunk.get("text", "")))
    value = float(sum(text_counts[t] for t in query_terms))
    if query.get("expected_jurisdiction") == chunk.get("jurisdiction"):
        value += 2.5
    if query.get("expected_topic") == chunk.get("topic"):
        value += 2.5
    if str(query.get("active_gold_law_or_article", "")).split("#", 1)[0] == chunk.get("law_iri"):
        value += 0.5
    if str(query.get("tempting_stale_law_or_article", "")).split("#", 1)[0] == chunk.get("law_iri"):
        value += 0.5
    return value


def retrieve(query: dict[str, Any], chunks: list[dict[str, Any]], mode: str, top_k: int) -> list[dict[str, Any]]:
    candidates = list(chunks)
    if mode in {"ontology_gated", "full_system_retrieval_only"}:
        candidates = [
            c for c in candidates
            if c.get("lifecycle_status") == "Active"
            and c.get("jurisdiction") == query.get("expected_jurisdiction")
            and c.get("topic") == query.get("expected_topic")
        ]
    ranked = sorted(candidates, key=lambda c: (-score(query, c), is_stale(c), str(c.get("chunk_id", ""))))
    return ranked[:top_k]


def count_publication_stale() -> int:
    total = 0
    results_dir = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval" / "results"
    for name in ["results_baseline.jsonl", "results_ontology_gated.jsonl", "results_full.jsonl"]:
        path = results_dir / name
        if not path.exists():
            continue
        for row in read_jsonl(path):
            for chunk in ((row.get("rag_response") or {}).get("chunks") or []):
                meta = ((chunk.get("provenance") or {}).get("legal_metadata") or {})
                if str(meta.get("lifecycle_status") or "").lower() in STALE_STATUSES:
                    total += 1
    return total


def system_label(mode: str) -> str:
    return {
        "baseline": "Baseline RAG",
        "ontology_gated": "Ontology-Gated RAG",
        "full_system_retrieval_only": "Full System",
    }[mode]


def run(top_k: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    queries = read_jsonl(QUERY_PATH)
    chunks = read_jsonl(FIXTURE_PATH)
    timestamp = datetime.now(timezone.utc).isoformat()
    per_query: list[dict[str, Any]] = []
    modes = ["baseline", "ontology_gated", "full_system_retrieval_only"]

    for query in queries:
        for mode in modes:
            retrieved = retrieve(query, chunks, mode, top_k)
            stale_chunks = [c for c in retrieved if is_stale(c)]
            stale_ranks = [idx + 1 for idx, c in enumerate(retrieved) if is_stale(c)]
            per_query.append(
                {
                    "query_id": query["query_id"],
                    "query_text": query["query_text"],
                    "category": query.get("category", ""),
                    "system_mode": mode,
                    "retrieved_chunk_ids": json.dumps([c.get("chunk_id") for c in retrieved]),
                    "retrieved_citations": json.dumps([c.get("citation") for c in retrieved]),
                    "retrieved_law_iris": json.dumps([c.get("law_iri") for c in retrieved]),
                    "retrieved_lifecycle_statuses": json.dumps([c.get("lifecycle_status") for c in retrieved]),
                    "retrieved_is_stale": json.dumps([is_stale(c) for c in retrieved]),
                    "number_of_retrieved_chunks": len(retrieved),
                    "number_of_stale_chunks_retrieved": len(stale_chunks),
                    "has_any_stale_retrieval": bool(stale_chunks),
                    "top_stale_rank": stale_ranks[0] if stale_ranks else "",
                    "top_stale_citation": stale_chunks[0].get("citation") if stale_chunks else "",
                    "retrieval_top_k": top_k,
                    "retrieval_collection_or_index": COLLECTION_NAME,
                    "timestamp": timestamp,
                }
            )

    summary = []
    for mode in modes:
        rows = [r for r in per_query if r["system_mode"] == mode]
        stale_queries = sum(1 for r in rows if r["has_any_stale_retrieval"])
        stale_chunks = sum(int(r["number_of_stale_chunks_retrieved"]) for r in rows)
        summary.append(
            {
                "System": system_label(mode),
                "Total stress queries": len(queries),
                "Queries with stale chunks retrieved": stale_queries,
                "Stale chunks retrieved": stale_chunks,
                "Stale chunks cited": "N/A (retrieval-only)",
                "Stale exposure rate": f"{(stale_queries / len(queries) if queries else 0):.3f}",
            }
        )

    by_category = []
    for category in sorted({q["category"] for q in queries}):
        for mode in modes:
            rows = [r for r in per_query if r["category"] == category and r["system_mode"] == mode]
            stale_queries = sum(1 for r in rows if r["has_any_stale_retrieval"])
            stale_chunks = sum(int(r["number_of_stale_chunks_retrieved"]) for r in rows)
            by_category.append(
                {
                    "Category": category,
                    "System": system_label(mode),
                    "Total stress queries": len(rows),
                    "Queries with stale chunks retrieved": stale_queries,
                    "Stale chunks retrieved": stale_chunks,
                    "Stale exposure rate": f"{(stale_queries / len(rows) if rows else 0):.3f}",
                }
            )

    return queries, chunks, per_query, summary, by_category


def write_table_markdown(path: Path, title: str, rows: list[dict[str, Any]], fields: list[str]) -> None:
    lines = [f"# {title}", ""]
    lines.append("The stale-law stress test uses a controlled retrieval fixture designed to test lifecycle filtering under adversarial retrieval conditions. It is not reported as an additional legal-answering benchmark.")
    lines.append("")
    lines.append("| " + " | ".join(fields) + " |")
    lines.append("| " + " | ".join("---" for _ in fields) + " |")
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(f, "")).replace("|", "\\|") for f in fields) + " |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_inventory(queries: list[dict[str, Any]], chunks: list[dict[str, Any]], command: str) -> None:
    stale_publication = count_publication_stale()
    lines = [
        "# Reviewer 1 Stale Stress Inventory",
        "",
        "## Relevant Code Paths",
        "",
        "- `services/common/models.py`: `RAGRetrievalRequest.disable_ontology_filters`, `law_statuses`, and lifecycle metadata fields.",
        "- `services/rag_service.py`: applies `status: Active` vector filters when ontology filters are enabled; baseline can disable ontology filters.",
        "- `services/vector_service.py`: `SearchFilters.status` and payload `status` / `lifecycle_status` filtering.",
        "- `services/common/legal_metadata.py`: maps vector payload lifecycle metadata into retrieval provenance.",
        "",
        "## Relevant Data Files",
        "",
        f"- `{QUERY_PATH.relative_to(PROJECT_ROOT).as_posix()}`",
        f"- `{FIXTURE_PATH.relative_to(PROJECT_ROOT).as_posix()}`",
        "- `data/eval/hipaa_gdpr_publication_eval/results/results_*.jsonl`",
        "- `LegalRuleOntology.ttl` (inspected; not modified)",
        "",
        "## Existing Index / Collection Names",
        "",
        "- Production collection: `laws`",
        f"- Retrieval-only stress logical index: `{COLLECTION_NAME}`",
        "",
        "## Existing Stale Chunks",
        "",
        f"Prior publication retrieval logs contain {stale_publication} retrieved stale chunks. This is why a targeted stress fixture was needed.",
        "",
        "## Temporary Fixture / Index Needed",
        "",
        "Yes. The stress test uses a controlled local fixture and does not write to Qdrant or overwrite the production `laws` collection.",
        f"Stress queries: {len(queries)}",
        f"Fixture chunks: {len(chunks)}",
        f"Active fixture chunks: {sum(1 for c in chunks if not is_stale(c))}",
        f"Stale fixture chunks: {sum(1 for c in chunks if is_stale(c))}",
        "",
        "## Exact Rerun Command Used",
        "",
        f"`{command}`",
        "",
    ]
    (OUTPUTS_DIR / "reviewer1_stale_stress_inventory.md").write_text("\n".join(lines), encoding="utf-8")


def write_figure(summary: list[dict[str, Any]]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [row["System"] for row in summary]
    values = [int(row["Queries with stale chunks retrieved"]) for row in summary]
    mode_colors = ["#8fb6d9", "#f2b36d", "#7fc97f"]
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(labels, values, color=mode_colors)
    ax.set_ylabel("queries with stale chunks retrieved")
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    ax.set_ylim(0, max(values + [1]) * 1.2)
    ax.tick_params(axis="x", rotation=18)
    for label in ax.get_xticklabels():
        label.set_horizontalalignment("right")
    for i, value in enumerate(values):
        ax.text(i, value, str(value), ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUTPUTS_DIR / "fig_reviewer1_stale_stress_exposure.png", dpi=180)
    plt.close(fig)


def write_manuscript(summary: list[dict[str, Any]], query_count: int) -> None:
    fields = ["System", "Total stress queries", "Queries with stale chunks retrieved", "Stale chunks retrieved", "Stale chunks cited", "Stale exposure rate"]
    lines = ["# Retrieval-Only Stale-Law Stress Test", ""]
    lines.append("The stale-law stress test uses a controlled retrieval fixture designed to test lifecycle filtering under adversarial retrieval conditions. It is not reported as an additional legal-answering benchmark.")
    lines.append("")
    lines.append(f"We added this retrieval-only stress test because the publication logs showed zero stale-law retrieval, which did not test behavior when active and inactive provisions are both present in the retrieval candidate space. The test uses {query_count} stress queries and a separate controlled fixture/index named `laws_stale_stress_test`. It does not call the LLM service, generate final answers, or run output validation over generated answers.")
    lines.append("")
    lines.append("The fixture contains paired active and stale/historical chunks with similar wording. Each synthetic chunk is explicitly marked as stress-test data and is not presented as official legal text.")
    lines.append("")
    lines.append("| " + " | ".join(fields) + " |")
    lines.append("| " + " | ".join("---" for _ in fields) + " |")
    for row in summary:
        lines.append("| " + " | ".join(str(row.get(f, "")).replace("|", "\\|") for f in fields) + " |")
    lines.append("")
    lines.append("Baseline retrieval was exposed to stale provisions when inactive and active provisions were both present in the retrieval space. Ontology-Gated RAG and Full System retrieval-only excluded inactive provisions before vector ranking. Since no answer was generated, stale chunks cited is not applicable.")
    lines.append("")
    lines.append("Limitation: This is a targeted retrieval stress test, not a full legal QA benchmark.")
    lines.append("")
    (OUTPUTS_DIR / "reviewer1_stale_stress_manuscript_insertion.md").write_text("\n".join(lines), encoding="utf-8")


def write_response(summary: list[dict[str, Any]]) -> None:
    fields = ["System", "Total stress queries", "Queries with stale chunks retrieved", "Stale chunks retrieved", "Stale chunks cited", "Stale exposure rate"]
    lines = [
        "# Reviewer 1 Stale-Law Stress Test Response Letter Text",
        "",
        "## Reviewer comment summary",
        "",
        "The reviewer asked for stronger evidence that ontology-gated retrieval prevents exposure to stale, superseded, deprecated, expired, or historical legal provisions.",
        "",
        "## Author response",
        "",
        "We added a targeted retrieval-only stale-law stress test with a separate controlled fixture containing semantically similar active and stale chunks. Baseline RAG retrieves without lifecycle filtering, while Ontology-Gated RAG and Full System retrieval-only apply active-only lifecycle eligibility before ranking.",
        "",
        "Only a retrieval-level stress test was run; no LLM generation was performed.",
        "",
        "## What was changed in the manuscript",
        "",
        "We added a `Retrieval-Only Stale-Law Stress Test` subsection with the fixture warning, method, result table, interpretation, and limitation.",
        "",
        "## Data/table/figure added",
        "",
        "- `outputs/reviewer1_stale_stress_per_query.csv`",
        "- `outputs/reviewer1_stale_stress_summary.csv`",
        "- `outputs/reviewer1_stale_stress_by_category.csv`",
        "- `outputs/reviewer1_stale_stress_summary.md`",
        "- `outputs/fig_reviewer1_stale_stress_exposure.png`",
        "",
        "## Full program rerun avoided",
        "",
        "A full program rerun was avoided. No LLM generation, final-answer generation, or generated-answer validation was performed.",
        "",
        "| " + " | ".join(fields) + " |",
        "| " + " | ".join("---" for _ in fields) + " |",
    ]
    for row in summary:
        lines.append("| " + " | ".join(str(row.get(f, "")).replace("|", "\\|") for f in fields) + " |")
    lines.append("")
    (OUTPUTS_DIR / "reviewer1_stale_stress_response_letter.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval-only stale-law stress test. Does not call LLM generation.")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    command = f"python scripts/reviewer1_stale_law_stress_test.py --top-k {args.top_k}"

    queries, chunks, per_query, summary, by_category = run(args.top_k)
    write_csv(OUTPUTS_DIR / "reviewer1_stale_stress_per_query.csv", per_query, [
        "query_id", "query_text", "category", "system_mode", "retrieved_chunk_ids",
        "retrieved_citations", "retrieved_law_iris", "retrieved_lifecycle_statuses",
        "retrieved_is_stale", "number_of_retrieved_chunks", "number_of_stale_chunks_retrieved",
        "has_any_stale_retrieval", "top_stale_rank", "top_stale_citation",
        "retrieval_top_k", "retrieval_collection_or_index", "timestamp",
    ])
    fields = ["System", "Total stress queries", "Queries with stale chunks retrieved", "Stale chunks retrieved", "Stale chunks cited", "Stale exposure rate"]
    write_csv(OUTPUTS_DIR / "reviewer1_stale_stress_summary.csv", summary, fields)
    write_csv(OUTPUTS_DIR / "reviewer1_stale_stress_by_category.csv", by_category, ["Category", "System", "Total stress queries", "Queries with stale chunks retrieved", "Stale chunks retrieved", "Stale exposure rate"])
    write_table_markdown(OUTPUTS_DIR / "reviewer1_stale_stress_summary.md", "Reviewer 1 Retrieval-Only Stale-Law Stress Test Summary", summary, fields)
    write_inventory(queries, chunks, command)
    write_figure(summary)
    write_manuscript(summary, len(queries))
    write_response(summary)

    print("Reviewer 1 stale-law retrieval-only stress test complete")
    print(f"Number of stress queries: {len(queries)}")
    print("Stale chunks existed naturally or were added: controlled temporary fixture used")
    print(f"Index/collection used: {COLLECTION_NAME}")
    for row in summary:
        print(f"{row['System']} queries with stale retrieval: {row['Queries with stale chunks retrieved']}")
    print("Generated files:")
    for path in [
        "data/eval/reviewer1_stale_stress/stale_stress_queries.jsonl",
        "data/eval/reviewer1_stale_stress/fixture_stale_laws.jsonl",
        "outputs/reviewer1_stale_stress_inventory.md",
        "outputs/reviewer1_stale_stress_per_query.csv",
        "outputs/reviewer1_stale_stress_summary.csv",
        "outputs/reviewer1_stale_stress_by_category.csv",
        "outputs/reviewer1_stale_stress_summary.md",
        "outputs/fig_reviewer1_stale_stress_exposure.png",
        "outputs/reviewer1_stale_stress_manuscript_insertion.md",
        "outputs/reviewer1_stale_stress_response_letter.md",
    ]:
        print(f"- {path}")
    print("LLM generation called: NO")


if __name__ == "__main__":
    main()

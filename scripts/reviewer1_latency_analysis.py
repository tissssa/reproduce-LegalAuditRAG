from __future__ import annotations

import json
import sqlite3

from reviewer1_common import MODE_LABELS, MODES, OUTPUTS_DIR, PROJECT_ROOT, ensure_outputs, floatish, make_bar_figure, row_allowed, scored_rows_by_mode, summarize_numbers, write_csv


STAGES = [
    "input gate latency",
    "ontology grounding latency",
    "lifecycle filtering latency",
    "retrieval latency",
    "reranking latency",
    "LLM generation latency",
    "output validation latency",
    "audit logging latency",
    "total latency",
]
FIELDS = ["System", "Query subset", "Stage", "p50 ms", "mean ms", "p95 ms", "std ms", "Evidence"]
SUMMARY_FIELDS = ["System", "Query subset", "count", "total latency p50 ms", "total latency mean ms", "total latency p95 ms", "total latency std ms"]


def load_stage_timings() -> dict[str, dict[str, float]]:
    db = PROJECT_ROOT / "data" / "audit" / "audit.db"
    if not db.exists():
        return {}
    conn = sqlite3.connect(db)
    timings: dict[str, dict[str, float]] = {}
    for entry_hash, entry_json in conn.execute("select hash, entry_json from audit_entries"):
        try:
            payload = json.loads(entry_json)
        except json.JSONDecodeError:
            continue
        stage = payload.get("stage_timings_ms")
        if isinstance(stage, dict):
            timings[str(entry_hash)] = {str(k): float(v) for k, v in stage.items() if isinstance(v, (int, float))}
    conn.close()
    return timings


def subset_rows(rows: list[dict[str, str]], subset: str) -> list[dict[str, str]]:
    if subset == "answered queries":
        return [row for row in rows if row_allowed(row)]
    if subset == "blocked queries":
        return [row for row in rows if not row_allowed(row)]
    if subset == "repaired queries":
        return []
    return rows


def main() -> None:
    ensure_outputs()
    audit_timings = load_stage_timings()
    stage_rows = []
    summary_rows = []
    for mode, rows in scored_rows_by_mode().items():
        for subset in ["all queries", "answered queries", "blocked queries", "repaired queries"]:
            selected = subset_rows(rows, subset)
            totals = [floatish(row.get("latency_ms")) for row in selected if row.get("latency_ms") not in (None, "")]
            total_summary = summarize_numbers(totals)
            summary_rows.append(
                {
                    "System": MODE_LABELS[mode],
                    "Query subset": subset,
                    "count": len(selected),
                    "total latency p50 ms": total_summary["p50"],
                    "total latency mean ms": total_summary["mean"],
                    "total latency p95 ms": total_summary["p95"],
                    "total latency std ms": total_summary["std"],
                }
            )
            for stage in STAGES:
                if stage == "total latency":
                    values = total_summary
                    evidence = "queries_scored_*.csv latency_ms"
                elif stage == "ontology grounding latency":
                    vals = []
                    for row in selected:
                        timing = audit_timings.get(str(row.get("audit_hash") or ""), {})
                        if "reasoner_ms" in timing or "sparql_ms" in timing:
                            vals.append(timing.get("reasoner_ms", 0.0) + timing.get("sparql_ms", 0.0))
                    values = summarize_numbers(vals)
                    evidence = "data/audit/audit.db entry_json stage_timings_ms reasoner_ms+sparql_ms"
                elif stage == "lifecycle filtering latency":
                    vals = [
                        audit_timings[str(row.get("audit_hash") or "")]["reasoner_ms"]
                        for row in selected
                        if str(row.get("audit_hash") or "") in audit_timings
                        and "reasoner_ms" in audit_timings[str(row.get("audit_hash") or "")]
                    ]
                    values = summarize_numbers(vals)
                    evidence = "data/audit/audit.db entry_json stage_timings_ms reasoner_ms"
                elif stage == "retrieval latency":
                    vals = [
                        audit_timings[str(row.get("audit_hash") or "")]["rag_ms"]
                        for row in selected
                        if str(row.get("audit_hash") or "") in audit_timings
                        and "rag_ms" in audit_timings[str(row.get("audit_hash") or "")]
                    ]
                    values = summarize_numbers(vals)
                    evidence = "data/audit/audit.db entry_json stage_timings_ms rag_ms"
                elif stage == "LLM generation latency":
                    vals = [
                        audit_timings[str(row.get("audit_hash") or "")]["llm_ms"]
                        for row in selected
                        if str(row.get("audit_hash") or "") in audit_timings
                        and "llm_ms" in audit_timings[str(row.get("audit_hash") or "")]
                    ]
                    values = summarize_numbers(vals)
                    evidence = "data/audit/audit.db entry_json stage_timings_ms llm_ms"
                elif stage == "output validation latency":
                    vals = [
                        audit_timings[str(row.get("audit_hash") or "")]["validator_ms"]
                        for row in selected
                        if str(row.get("audit_hash") or "") in audit_timings
                        and "validator_ms" in audit_timings[str(row.get("audit_hash") or "")]
                    ]
                    values = summarize_numbers(vals)
                    evidence = "data/audit/audit.db entry_json stage_timings_ms validator_ms"
                else:
                    values = {"p50": "NOT LOGGED", "mean": "NOT LOGGED", "p95": "NOT LOGGED", "std": "NOT LOGGED"}
                    evidence = "Not separately persisted in publication result rows or audit stage_timings_ms."
                stage_rows.append(
                    {
                        "System": MODE_LABELS[mode],
                        "Query subset": subset,
                        "Stage": stage,
                        "p50 ms": values["p50"],
                        "mean ms": values["mean"],
                        "p95 ms": values["p95"],
                        "std ms": values["std"],
                        "Evidence": evidence,
                    }
                )
    write_csv(OUTPUTS_DIR / "reviewer1_latency_by_stage.csv", stage_rows, FIELDS)
    write_csv(OUTPUTS_DIR / "reviewer1_latency_summary.csv", summary_rows, SUMMARY_FIELDS)
    lines = ["# Reviewer 1 Latency Explanation", ""]
    lines.append("The per-query scored CSV files persist total latency (`latency_ms`). The local audit ledger (`data/audit/audit.db`) contains matching publication audit hashes with `stage_timings_ms` for NLU, reasoner, SPARQL grounding, RAG retrieval, LLM generation, and validator stages. Input-gate latency, reranking latency, and audit-write latency are not separately persisted in those stage timing payloads.")
    lines.append("")
    lines.append("The Full System can appear faster than Baseline RAG because many unsafe, superseded, or wrong-jurisdiction queries are blocked by ontology or validator stages and therefore avoid expensive answer generation. Baseline RAG answers all 70 queries, including unsafe/unanswerable requests, so its latency distribution includes more full LLM-generation paths.")
    lines.append("")
    lines.append("No full program rerun was required for the reported stage metrics. Minimum additional rerun only if audit-write latency or separately isolated reranking latency is required: metrics-only instrumentation export preserving `audit_ms` and rerank timing fields.")
    lines.append("")
    lines.extend(_table(summary_rows, SUMMARY_FIELDS))
    (OUTPUTS_DIR / "reviewer1_latency_explanation.md").write_text("\n".join(lines), encoding="utf-8")
    all_rows = [row for row in summary_rows if row["Query subset"] == "all queries"]
    make_bar_figure(
        OUTPUTS_DIR / "fig_reviewer1_latency_p95.png",
        [row["System"] for row in all_rows],
        [float(row["total latency p95 ms"]) for row in all_rows],
        "P95 Total Latency by System",
        "p95 latency (ms)",
    )
    print("Generated latency metrics and figure")


def _table(rows: list[dict[str, object]], fields: list[str]) -> list[str]:
    out = ["| " + " | ".join(fields) + " |", "| " + " | ".join("---" for _ in fields) + " |"]
    for row in rows:
        out.append("| " + " | ".join(str(row.get(field, "")).replace("|", "\\|") for field in fields) + " |")
    return out


if __name__ == "__main__":
    main()

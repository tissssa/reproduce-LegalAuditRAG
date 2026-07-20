from __future__ import annotations

from reviewer1_common import (
    CATEGORY_LABELS,
    MODE_LABELS,
    MODES,
    OUTPUTS_DIR,
    REQUESTED_CATEGORIES,
    category_for,
    chunks_for_raw_row,
    ensure_outputs,
    load_ground_truth,
    make_bar_figure,
    raw_rows_by_mode,
    write_csv,
    write_markdown_table,
)


FIELDS = ["System", "total queries", "strict Recall@k", "hierarchical Recall@k", "strict hits", "hierarchical hits"]
CAT_FIELDS = ["System", "Category", "total queries", "strict Recall@k", "hierarchical Recall@k", "strict hits", "hierarchical hits"]


def norm_iri(value: str) -> str:
    return (value or "").strip().rstrip("/")


def parent(value: str) -> str:
    value = norm_iri(value)
    for marker in ("#art-", "#p-", "#section-"):
        if marker in value:
            return value.split(marker, 1)[0]
    return value


def retrieved_keys(chunk: dict[str, object]) -> set[str]:
    prov = chunk.get("provenance") or {}
    if not isinstance(prov, dict):
        return set()
    meta = prov.get("legal_metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    law = str(prov.get("law_iri") or "")
    article = str(prov.get("article_number") or "")
    keys = {str(chunk.get("id") or ""), law, parent(law)}
    if law and article:
        keys.add(f"{law}#art-{article}")
    if meta.get("canonical_citation"):
        keys.add(str(meta.get("canonical_citation")))
    return {norm_iri(k) for k in keys if k}


def hierarchical_hit(raw_row: dict[str, object], gt_row: dict[str, object]) -> tuple[bool, bool]:
    golds = [norm_iri(str(g)) for g in (gt_row.get("gold_citations") or gt_row.get("expected_citation_irises") or [])]
    chunks = chunks_for_raw_row(raw_row)
    keys = set()
    for chunk in chunks:
        keys.update(retrieved_keys(chunk))
    strict = any(g in keys for g in golds)
    if strict:
        return True, True
    expected_jurs = set(gt_row.get("expected_jurisdictions") or ([gt_row.get("jurisdiction")] if gt_row.get("jurisdiction") else []))
    expected_topic = str(gt_row.get("topic") or "")
    for chunk in chunks:
        prov = chunk.get("provenance") or {}
        meta = (prov.get("legal_metadata") or {}) if isinstance(prov, dict) else {}
        law = norm_iri(str(prov.get("law_iri") or "")) if isinstance(prov, dict) else ""
        chunk_jur = str(meta.get("jurisdiction") or "")
        chunk_topic = str(meta.get("legal_topic") or meta.get("topic") or "")
        for gold in golds:
            gold_parent = parent(gold)
            if law and (law == gold_parent or law.startswith(gold_parent) or gold_parent.startswith(law)):
                return False, True
            same_family = gold_parent and law and (
                ("GDPR" in gold_parent and "GDPR" in law)
                or ("HIPAA" in gold_parent and "HIPAA" in law)
                or ("HITECH" in gold_parent and ("HITECH" in law or "HIPAA" in law))
            )
            if same_family and (not expected_jurs or chunk_jur in expected_jurs) and (not expected_topic or chunk_topic == expected_topic or chunk_topic):
                return False, True
    return False, False


def summarize(rows: list[dict[str, object]], gt: dict[str, dict[str, object]]) -> dict[str, object]:
    strict_hits = 0
    hier_hits = 0
    for row in rows:
        strict, hier = hierarchical_hit(row, gt.get(str(row.get("query_id")), {}))
        strict_hits += 1 if strict else 0
        hier_hits += 1 if hier else 0
    total = len(rows)
    return {
        "total queries": total,
        "strict Recall@k": f"{(strict_hits / total if total else 0):.3f}",
        "hierarchical Recall@k": f"{(hier_hits / total if total else 0):.3f}",
        "strict hits": strict_hits,
        "hierarchical hits": hier_hits,
    }


def main() -> None:
    ensure_outputs()
    gt = load_ground_truth()
    raw = raw_rows_by_mode()
    rows = []
    cats = []
    for mode in MODES:
        rows.append({"System": MODE_LABELS[mode], **summarize(raw[mode], gt)})
        for category in REQUESTED_CATEGORIES:
            subset = [row for row in raw[mode] if category_for(str(row.get("query_id")), gt) == category]
            cats.append({"System": MODE_LABELS[mode], "Category": category, **summarize(subset, gt)})
    write_csv(OUTPUTS_DIR / "reviewer2_recall_strict_vs_hierarchical.csv", rows, FIELDS)
    write_csv(OUTPUTS_DIR / "reviewer2_hierarchical_recall_by_category.csv", cats, CAT_FIELDS)
    write_markdown_table(OUTPUTS_DIR / "reviewer2_hierarchical_recall_summary.md", "Reviewer 2 Strict versus Hierarchical Recall@k", rows, FIELDS)
    make_bar_figure(OUTPUTS_DIR / "fig_reviewer2_strict_vs_hierarchical_recall.png", [r["System"] for r in rows], [float(r["hierarchical Recall@k"]) for r in rows], "Hierarchical Recall@k", "recall")
    print("Generated hierarchical recall metrics")


if __name__ == "__main__":
    main()

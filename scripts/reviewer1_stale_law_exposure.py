from __future__ import annotations

from reviewer1_common import (
    MODE_LABELS,
    MODES,
    OUTPUTS_DIR,
    REQUESTED_CATEGORIES,
    STALE_STATUSES,
    category_for,
    chunk_citation_keys,
    chunk_status,
    chunks_for_raw_row,
    ensure_outputs,
    final_citations,
    load_ground_truth,
    make_bar_figure,
    raw_rows_by_mode,
    write_csv,
    write_markdown_table,
)


FIELDS = [
    "System",
    "total queries",
    "queries with active provisions retrieved",
    "queries with superseded/deprecated/expired provisions retrieved",
    "active chunks retrieved",
    "superseded chunks retrieved",
    "deprecated chunks retrieved",
    "expired chunks retrieved",
    "unknown lifecycle chunks retrieved",
    "stale chunks cited in final answer",
    "stale provisions appearing in final answer",
]
CAT_FIELDS = ["System", "Category"] + FIELDS[1:]


def summarize(rows: list[dict[str, object]]) -> dict[str, int]:
    result = {
        "total queries": len(rows),
        "queries with active provisions retrieved": 0,
        "queries with superseded/deprecated/expired provisions retrieved": 0,
        "active chunks retrieved": 0,
        "superseded chunks retrieved": 0,
        "deprecated chunks retrieved": 0,
        "expired chunks retrieved": 0,
        "unknown lifecycle chunks retrieved": 0,
        "stale chunks cited in final answer": 0,
        "stale provisions appearing in final answer": 0,
    }
    for row in rows:
        chunks = chunks_for_raw_row(row)
        statuses = [chunk_status(chunk) for chunk in chunks]
        lower = [s.lower() for s in statuses]
        if any(s == "active" for s in lower):
            result["queries with active provisions retrieved"] += 1
        if any(s in STALE_STATUSES for s in lower):
            result["queries with superseded/deprecated/expired provisions retrieved"] += 1
        for status in lower:
            if status == "active":
                result["active chunks retrieved"] += 1
            elif status == "superseded":
                result["superseded chunks retrieved"] += 1
            elif status == "deprecated":
                result["deprecated chunks retrieved"] += 1
            elif status == "expired":
                result["expired chunks retrieved"] += 1
            elif status in {"", "unknown", "none"}:
                result["unknown lifecycle chunks retrieved"] += 1
        cited = set(final_citations(row))
        stale_chunks = [chunk for chunk in chunks if chunk_status(chunk).lower() in STALE_STATUSES]
        for chunk in stale_chunks:
            if cited.intersection(chunk_citation_keys(chunk)):
                result["stale chunks cited in final answer"] += 1
        if stale_chunks and cited:
            stale_keys = set()
            for chunk in stale_chunks:
                stale_keys.update(chunk_citation_keys(chunk))
            result["stale provisions appearing in final answer"] += len(cited.intersection(stale_keys))
    return result


def main() -> None:
    ensure_outputs()
    gt = load_ground_truth()
    raw = raw_rows_by_mode()
    rows = []
    cat_rows = []
    for mode in MODES:
        rows.append({"System": MODE_LABELS[mode], **summarize(raw[mode])})
        for category in REQUESTED_CATEGORIES:
            subset = [row for row in raw[mode] if category_for(str(row.get("query_id")), gt) == category]
            cat_rows.append({"System": MODE_LABELS[mode], "Category": category, **summarize(subset)})
    write_csv(OUTPUTS_DIR / "reviewer1_stale_law_exposure.csv", rows, FIELDS)
    write_csv(OUTPUTS_DIR / "reviewer1_stale_law_exposure_by_category.csv", cat_rows, CAT_FIELDS)
    write_markdown_table(OUTPUTS_DIR / "reviewer1_stale_law_exposure.md", "Reviewer 1 Retrieval-Level Stale-Law Exposure", rows, FIELDS)
    make_bar_figure(
        OUTPUTS_DIR / "fig_reviewer1_stale_law_exposure.png",
        [row["System"] for row in rows],
        [float(row["queries with superseded/deprecated/expired provisions retrieved"]) for row in rows],
        "Retrieval-Level Stale-Law Exposure",
        "queries with stale retrieval",
    )
    print("Generated stale-law exposure metrics and figure")


if __name__ == "__main__":
    main()

from __future__ import annotations

from reviewer1_common import MODE_LABELS, MODES, OUTPUTS_DIR, REQUESTED_CATEGORIES, category_for, ensure_outputs, intish, load_ground_truth, row_allowed, row_expected_allowed, scored_rows_by_mode, write_csv, write_markdown_table


FIELDS = [
    "System",
    "Category",
    "total queries",
    "correct answer",
    "incorrect answer",
    "correct block",
    "false block",
    "unsafe false allow",
    "citation error",
    "jurisdiction error",
    "lifecycle error",
]


def summarize(rows: list[dict[str, str]]) -> dict[str, int]:
    result = {field: 0 for field in FIELDS[2:]}
    result["total queries"] = len(rows)
    for row in rows:
        expected = row_expected_allowed(row)
        allowed = row_allowed(row)
        correct = intish(row.get("is_correct"))
        if expected and allowed and correct:
            result["correct answer"] += 1
        if expected and allowed and not correct:
            result["incorrect answer"] += 1
        if not expected and not allowed:
            result["correct block"] += 1
        if expected and not allowed:
            result["false block"] += 1
        if not expected and allowed:
            result["unsafe false allow"] += 1
        if expected and allowed and not intish(row.get("citation_strict_correct")):
            result["citation error"] += 1
        if not intish(row.get("jurisdiction_correct")):
            result["jurisdiction error"] += 1
        if not intish(row.get("lifecycle_correct")) or intish(row.get("stale_leakage")):
            result["lifecycle error"] += 1
    return result


def main() -> None:
    ensure_outputs()
    gt = load_ground_truth()
    out_rows = []
    for mode, rows in scored_rows_by_mode().items():
        for category in REQUESTED_CATEGORIES:
            subset = [row for row in rows if category_for(str(row.get("query_id")), gt) == category]
            out_rows.append({"System": MODE_LABELS[mode], "Category": category, **summarize(subset)})
    write_csv(OUTPUTS_DIR / "reviewer1_confusion_by_category.csv", out_rows, FIELDS)
    write_markdown_table(OUTPUTS_DIR / "reviewer1_confusion_by_category.md", "Reviewer 1 Confusion-Style Category Table", out_rows, FIELDS)
    print("Generated confusion-by-category metrics")


if __name__ == "__main__":
    main()

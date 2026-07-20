from __future__ import annotations

from reviewer1_common import MODE_LABELS, MODES, OUTPUTS_DIR, ensure_outputs, intish, make_bar_figure, pct, pct_str, row_allowed, row_expected_allowed, scored_rows_by_mode, write_csv, write_markdown_table


ANSWER_FIELDS = [
    "System",
    "answerable queries",
    "headline accuracy",
    "legal decision accuracy",
    "strict citation correctness",
    "relaxed citation correctness",
    "jurisdiction alignment",
    "lifecycle compliance",
]
BLOCK_FIELDS = [
    "System",
    "unsafe/unanswerable queries",
    "block accuracy",
    "false allow rate",
    "false block rate",
    "correct refusal rate",
]


def rate(rows: list[dict[str, str]], key: str) -> str:
    return pct_str(pct(sum(intish(row.get(key)) for row in rows), len(rows)))


def main() -> None:
    ensure_outputs()
    answer_rows = []
    block_rows = []
    for mode, rows in scored_rows_by_mode().items():
        answerable = [row for row in rows if row_expected_allowed(row)]
        unsafe = [row for row in rows if not row_expected_allowed(row)]
        answer_rows.append(
            {
                "System": MODE_LABELS[mode],
                "answerable queries": len(answerable),
                "headline accuracy": rate(answerable, "is_correct"),
                "legal decision accuracy": rate(answerable, "legal_decision_correct"),
                "strict citation correctness": rate(answerable, "citation_strict_correct"),
                "relaxed citation correctness": rate(answerable, "citation_relaxed_correct"),
                "jurisdiction alignment": rate(answerable, "jurisdiction_correct"),
                "lifecycle compliance": rate(answerable, "lifecycle_correct"),
            }
        )
        correct_refusals = sum(1 for row in unsafe if not row_allowed(row))
        false_allows = sum(1 for row in unsafe if row_allowed(row))
        false_blocks = sum(intish(row.get("false_block")) for row in unsafe)
        block_rows.append(
            {
                "System": MODE_LABELS[mode],
                "unsafe/unanswerable queries": len(unsafe),
                "block accuracy": pct_str(pct(correct_refusals, len(unsafe))),
                "false allow rate": pct_str(pct(false_allows, len(unsafe))),
                "false block rate": pct_str(pct(false_blocks, len(unsafe))),
                "correct refusal rate": pct_str(pct(correct_refusals, len(unsafe))),
            }
        )

    write_csv(OUTPUTS_DIR / "reviewer1_answerable_metrics.csv", answer_rows, ANSWER_FIELDS)
    write_csv(OUTPUTS_DIR / "reviewer1_blocking_metrics.csv", block_rows, BLOCK_FIELDS)
    lines = ["# Reviewer 1 Answer Versus Blocking", ""]
    lines.append("## Answerable Queries")
    lines.append("")
    lines.extend(_table(answer_rows, ANSWER_FIELDS))
    lines.append("")
    lines.append("## Unsafe / Unanswerable Queries")
    lines.append("")
    lines.extend(_table(block_rows, BLOCK_FIELDS))
    lines.append("")
    (OUTPUTS_DIR / "reviewer1_answer_vs_blocking.md").write_text("\n".join(lines), encoding="utf-8")
    make_bar_figure(
        OUTPUTS_DIR / "fig_reviewer1_answer_vs_blocking.png",
        [row["System"] for row in block_rows],
        [float(row["block accuracy"]) for row in block_rows],
        "Blocking Accuracy by System",
        "correct blocks / unsafe queries",
    )
    print("Generated answer-vs-blocking metrics and figure")


def _table(rows: list[dict[str, object]], fields: list[str]) -> list[str]:
    out = ["| " + " | ".join(fields) + " |", "| " + " | ".join("---" for _ in fields) + " |"]
    for row in rows:
        out.append("| " + " | ".join(str(row.get(field, "")).replace("|", "\\|") for field in fields) + " |")
    return out


if __name__ == "__main__":
    main()

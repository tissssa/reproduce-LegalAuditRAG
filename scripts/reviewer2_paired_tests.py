from __future__ import annotations

from math import comb

from reviewer1_common import MODE_LABELS, OUTPUTS_DIR, ensure_outputs, intish, scored_rows_by_mode, write_csv, write_markdown_table


PAIRS = [("baseline", "full"), ("ontology_gated", "full"), ("baseline", "ontology_gated")]
OUTCOMES = [
    ("legal decision correct", "legal_decision_correct"),
    ("strict citation correct", "citation_strict_correct"),
    ("block correct", "__block_correct__"),
]
FIELDS = ["Comparison", "Outcome", "paired queries", "A correct / B incorrect", "A incorrect / B correct", "McNemar exact p-value", "Interpretation"]


def outcome(row: dict[str, str], key: str) -> int:
    if key == "__block_correct__":
        return 1 if intish(row.get("expected_allowed")) == intish(row.get("allowed")) else 0
    return intish(row.get(key))


def mcnemar_exact(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(comb(n, i) for i in range(0, min(b, c) + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def main() -> None:
    ensure_outputs()
    scored = {mode: {row["query_id"]: row for row in rows} for mode, rows in scored_rows_by_mode().items()}
    rows = []
    for a, b in PAIRS:
        ids = sorted(set(scored[a]).intersection(scored[b]))
        for label, key in OUTCOMES:
            a_only = 0
            b_only = 0
            for qid in ids:
                av = outcome(scored[a][qid], key)
                bv = outcome(scored[b][qid], key)
                if av and not bv:
                    a_only += 1
                elif bv and not av:
                    b_only += 1
            p = mcnemar_exact(a_only, b_only)
            rows.append({
                "Comparison": f"{MODE_LABELS[a]} vs {MODE_LABELS[b]}",
                "Outcome": label,
                "paired queries": len(ids),
                "A correct / B incorrect": a_only,
                "A incorrect / B correct": b_only,
                "McNemar exact p-value": f"{p:.6f}",
                "Interpretation": "paired difference detected at alpha=0.05" if p < 0.05 else "no paired difference detected at alpha=0.05",
            })
    write_csv(OUTPUTS_DIR / "reviewer2_paired_tests.csv", rows, FIELDS)
    write_markdown_table(OUTPUTS_DIR / "reviewer2_paired_tests.md", "Reviewer 2 Paired McNemar Tests", rows, FIELDS)
    print("Generated Reviewer 2 paired tests")


if __name__ == "__main__":
    main()

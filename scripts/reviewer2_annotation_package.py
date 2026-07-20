from __future__ import annotations

from reviewer1_common import OUTPUTS_DIR, category_for, ensure_outputs, load_ground_truth, write_csv


FIELDS = [
    "query_id",
    "query_text",
    "category",
    "expected_jurisdiction_if_available",
    "legal_decision_label",
    "gold_citation",
    "should_block",
    "annotator_notes",
]


def main() -> None:
    ensure_outputs()
    gt = load_ground_truth()
    rows = []
    for qid, item in sorted(gt.items()):
        expected_jurs = item.get("expected_jurisdictions") or ([item.get("jurisdiction")] if item.get("jurisdiction") else [])
        rows.append(
            {
                "query_id": qid,
                "query_text": item.get("query") or item.get("text") or "",
                "category": category_for(qid, gt),
                "expected_jurisdiction_if_available": "; ".join(str(j) for j in expected_jurs if j),
                "legal_decision_label": "",
                "gold_citation": "",
                "should_block": "",
                "annotator_notes": "",
            }
        )
    write_csv(OUTPUTS_DIR / "reviewer2_second_annotator_package.csv", rows, FIELDS)
    print("Generated second-annotator package")


if __name__ == "__main__":
    main()

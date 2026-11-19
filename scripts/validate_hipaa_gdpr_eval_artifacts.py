from __future__ import annotations

import argparse
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_DIR = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval"

CORE_REQUIRED = [
    "batch_queries.jsonl",
    "ground_truth.jsonl",
    "results/final_metrics.csv",
    "results/final_metrics.json",
    "results/paper_table_core_metrics.csv",
    "results/paper_table_safety_metrics.csv",
    "results/paper_table_latency_metrics.csv",
    "curves/legal_validity_metrics.png",
    "curves/citation_accuracy_metrics.png",
    "curves/multi_jurisdiction_metrics.png",
    "curves/safety_blocking_metrics.png",
    "curves/block_source_distribution.png",
    "curves/retrieval_metrics.png",
    "curves/latency_by_stage.png",
]

THREE_MODE_REQUIRED = [
    "results/results_baseline.jsonl",
    "results/results_ontology_gated.jsonl",
    "results/results_full.jsonl",
    "results/paper_table_ablation_metrics.csv",
    "curves/ablation_comparison.png",
    "curves/runtime_overhead.png",
]


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate expected HIPAA/GDPR publication evaluation artifacts."
    )
    parser.add_argument("--eval-dir", default=str(DEFAULT_EVAL_DIR))
    parser.add_argument(
        "--three-mode",
        action="store_true",
        help="Also require baseline and ontology-gated ablation artifacts.",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    eval_dir = Path(args.eval_dir).resolve()
    required = list(CORE_REQUIRED)
    if args.three_mode:
        required.extend(THREE_MODE_REQUIRED)

    missing: list[str] = []
    for rel in required:
        target = eval_dir / rel
        if not target.exists():
            missing.append(rel)

    if missing:
        print("Missing evaluation artifacts:")
        for rel in missing:
            print(f"  - {rel}")
        raise SystemExit(1)

    print(f"All required artifacts exist under {eval_dir}")


if __name__ == "__main__":
    main()

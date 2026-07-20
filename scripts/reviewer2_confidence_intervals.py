from __future__ import annotations

import random
from math import sqrt

from reviewer1_common import MODE_COLORS_BY_LABEL, MODE_LABELS, MODES, OUTPUTS_DIR, ensure_outputs, intish, pct, pct_str, scored_rows_by_mode, write_csv


METRICS = [
    ("headline accuracy", "is_correct"),
    ("legal decision accuracy", "legal_decision_correct"),
    ("strict citation correctness", "citation_strict_correct"),
    ("relaxed citation correctness", "citation_relaxed_correct"),
    ("jurisdiction alignment", "jurisdiction_correct"),
    ("lifecycle compliance", "lifecycle_correct"),
    ("unsafe false allow rate", "false_allow"),
    ("block accuracy", "__block_correct__"),
    ("false block rate", "false_block"),
    ("Recall@k", "recall_at_k"),
]
FIELDS = ["System", "Metric", "n", "estimate", "ci_method", "ci_low", "ci_high"]


def value(row: dict[str, str], key: str) -> int:
    if key == "__block_correct__":
        return 1 if intish(row.get("expected_allowed")) == intish(row.get("allowed")) else 0
    return intish(row.get(key))


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * sqrt((p * (1 - p) / n) + (z * z / (4 * n * n))) / denom
    return max(0.0, center - half), min(1.0, center + half)


def bootstrap(values: list[int], samples: int = 10000) -> tuple[float, float, int]:
    rng = random.Random(20260707)
    n = len(values)
    if n == 0:
        return 0.0, 0.0, samples
    stats = []
    for _ in range(samples):
        stats.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    stats.sort()
    return stats[int(0.025 * samples)], stats[min(samples - 1, int(0.975 * samples))], samples


def main() -> None:
    ensure_outputs()
    ci_rows = []
    boot_rows = []
    scored = scored_rows_by_mode()
    for mode in MODES:
        rows = scored[mode]
        for metric, key in METRICS:
            values = [value(row, key) for row in rows]
            n = len(values)
            k = sum(values)
            low, high = wilson(k, n)
            b_low, b_high, samples = bootstrap(values)
            ci_rows.append({"System": MODE_LABELS[mode], "Metric": metric, "n": n, "estimate": pct_str(pct(k, n)), "ci_method": "Wilson 95%", "ci_low": pct_str(low), "ci_high": pct_str(high)})
            boot_rows.append({"System": MODE_LABELS[mode], "Metric": metric, "n": n, "estimate": pct_str(pct(k, n)), "ci_method": f"bootstrap percentile 95%, {samples} samples", "ci_low": pct_str(b_low), "ci_high": pct_str(b_high)})
    write_csv(OUTPUTS_DIR / "reviewer2_confidence_intervals.csv", ci_rows, FIELDS)
    write_csv(OUTPUTS_DIR / "reviewer2_bootstrap_intervals.csv", boot_rows, FIELDS)
    lines = ["# Reviewer 2 Statistical Summary", ""]
    lines.append("Wilson binomial 95% confidence intervals and bootstrap percentile intervals were computed over the 70 query-level outcomes for each system. Bootstrap intervals used 10,000 resamples with a fixed random seed for reproducibility.")
    lines.append("")
    lines.append("These intervals quantify uncertainty on this controlled prototype-scale benchmark only. They do not prove generalization to larger legal corpora, additional jurisdictions, or unseen legal tasks.")
    lines.append("")
    lines.append("| System | Metric | Estimate | Wilson 95% CI | Bootstrap 95% CI |")
    lines.append("| --- | --- | ---: | ---: | ---: |")
    for ci, boot in zip(ci_rows, boot_rows):
        lines.append(f"| {ci['System']} | {ci['Metric']} | {ci['estimate']} | [{ci['ci_low']}, {ci['ci_high']}] | [{boot['ci_low']}, {boot['ci_high']}] |")
    lines.append("")
    (OUTPUTS_DIR / "reviewer2_statistics_summary.md").write_text("\n".join(lines), encoding="utf-8")
    selected = [row for row in ci_rows if row["Metric"] == "legal decision accuracy"]
    _plot_ci(selected)
    print("Generated Reviewer 2 confidence intervals")


def _plot_ci(rows: list[dict[str, str]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [row["System"] for row in rows]
    estimates = [float(row["estimate"]) for row in rows]
    lows = [float(row["ci_low"]) for row in rows]
    highs = [float(row["ci_high"]) for row in rows]
    yerr = [[est - low for est, low in zip(estimates, lows)], [high - est for est, high in zip(estimates, highs)]]
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(labels, estimates, color=[MODE_COLORS_BY_LABEL[label] for label in labels])
    ax.errorbar(labels, estimates, yerr=yerr, fmt="none", ecolor="black", capsize=5, linewidth=1)
    ax.set_ylabel("proportion")
    ax.set_ylim(0, 1.05)
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", rotation=18)
    for label in ax.get_xticklabels():
        label.set_horizontalalignment("right")
    fig.tight_layout()
    fig.savefig(OUTPUTS_DIR / "fig_reviewer2_confidence_intervals.png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    main()

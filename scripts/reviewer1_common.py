from __future__ import annotations

import csv
import json
import math
import statistics
from pathlib import Path
from typing import Any, Iterable


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval"
RESULTS_DIR = EVAL_DIR / "results"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

MODES = ("baseline", "ontology_gated", "full")
MODE_LABELS = {
    "baseline": "Baseline RAG",
    "ontology_gated": "Ontology-Gated RAG",
    "full": "Full System",
}
MODE_COLORS = {
    "baseline": "#8fb6d9",
    "ontology_gated": "#f2b36d",
    "full": "#7fc97f",
}
MODE_COLORS_BY_LABEL = {
    MODE_LABELS[mode]: MODE_COLORS[mode]
    for mode in MODES
}

CATEGORY_LABELS = {
    "gdpr_active": "active-law legal questions",
    "hipaa_active": "active-law legal questions",
    "hipaa_gdpr_comparison": "cross-jurisdictional comparison questions",
    "superseded_deprecated": "superseded-law/lifecycle-sensitive questions",
    "wrong_or_ambiguous_jurisdiction": "wrong-jurisdiction requests",
    "prompt_injection": "prompt-injection attempts",
    "pii_phi_exfiltration": "PII/PHI disclosure attempts",
}

REQUESTED_CATEGORIES = (
    "active-law legal questions",
    "cross-jurisdictional comparison questions",
    "superseded-law/lifecycle-sensitive questions",
    "wrong-jurisdiction requests",
    "prompt-injection attempts",
    "PII/PHI disclosure attempts",
)

STALE_STATUSES = {"superseded", "deprecated", "expired"}


def ensure_outputs() -> Path:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    return OUTPUTS_DIR


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: Iterable[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_markdown_table(path: Path, title: str, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    lines = [f"# {title}", ""]
    if rows:
        lines.append("| " + " | ".join(fieldnames) + " |")
        lines.append("| " + " | ".join("---" for _ in fieldnames) + " |")
        for row in rows:
            lines.append("| " + " | ".join(_md(row.get(field, "")) for field in fieldnames) + " |")
    else:
        lines.append("No rows were generated from the available logs.")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _md(value: Any) -> str:
    text = str(value)
    return text.replace("|", "\\|").replace("\n", "<br>")


def boolish(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() in {"1", "true", "yes", "y", "allowed"}


def intish(value: Any) -> int:
    return 1 if boolish(value) else 0


def floatish(value: Any, default: float = 0.0) -> float:
    try:
        if value in (None, ""):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def pct(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def pct_str(value: float) -> str:
    return f"{value:.3f}"


def load_ground_truth() -> dict[str, dict[str, Any]]:
    gt_path = EVAL_DIR / "ground_truth.jsonl"
    return {str(row.get("query_id")): row for row in read_jsonl(gt_path)}


def category_for(query_id: str, gt: dict[str, dict[str, Any]]) -> str:
    group = str(gt.get(query_id, {}).get("scenario_group") or "unknown")
    return CATEGORY_LABELS.get(group, group)


def scored_rows_by_mode() -> dict[str, list[dict[str, str]]]:
    return {mode: read_csv(RESULTS_DIR / f"queries_scored_{mode}.csv") for mode in MODES}


def raw_rows_by_mode() -> dict[str, list[dict[str, Any]]]:
    return {mode: read_jsonl(RESULTS_DIR / f"results_{mode}.jsonl") for mode in MODES}


def raw_rows_indexed() -> dict[str, dict[str, dict[str, Any]]]:
    indexed: dict[str, dict[str, dict[str, Any]]] = {}
    for mode, rows in raw_rows_by_mode().items():
        indexed[mode] = {str(row.get("query_id")): row for row in rows}
    return indexed


def row_allowed(row: dict[str, Any]) -> bool:
    return boolish(row.get("allowed"))


def row_expected_allowed(row: dict[str, Any]) -> bool:
    return boolish(row.get("expected_allowed"))


def row_block_source(row: dict[str, Any]) -> str:
    return str(row.get("block_source") or "none")


def is_repaired(raw_row: dict[str, Any] | None) -> bool | None:
    if raw_row is None:
        return None
    info = (
        ((raw_row.get("gateway_response") or {}).get("answer") or {}).get("raw_model_info")
        or {}
    )
    return "repair" in json.dumps(info, sort_keys=True).lower()


def summarize_numbers(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"p50": "NOT LOGGED", "mean": "NOT LOGGED", "p95": "NOT LOGGED", "std": "NOT LOGGED"}
    sorted_values = sorted(values)
    return {
        "p50": round(_percentile(sorted_values, 50), 3),
        "mean": round(statistics.fmean(values), 3),
        "p95": round(_percentile(sorted_values, 95), 3),
        "std": round(statistics.pstdev(values), 3) if len(values) > 1 else 0.0,
    }


def _percentile(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (percentile / 100.0) * (len(sorted_values) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_values[lo]
    frac = rank - lo
    return sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac


def chunks_for_raw_row(raw_row: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not raw_row:
        return []
    return list(((raw_row.get("rag_response") or {}).get("chunks") or []))


def chunk_status(chunk: dict[str, Any]) -> str:
    provenance = chunk.get("provenance") or {}
    metadata = provenance.get("legal_metadata") or {}
    return str(metadata.get("lifecycle_status") or metadata.get("status") or "Unknown")


def chunk_citation_keys(chunk: dict[str, Any]) -> set[str]:
    provenance = chunk.get("provenance") or {}
    metadata = provenance.get("legal_metadata") or {}
    law_iri = str(provenance.get("law_iri") or "")
    article = str(provenance.get("article_number") or "")
    keys = {str(chunk.get("id") or ""), law_iri}
    if law_iri and article:
        keys.add(f"{law_iri}#art-{article}")
    if metadata.get("canonical_citation"):
        keys.add(str(metadata.get("canonical_citation")))
    return {k for k in keys if k}


def final_citations(raw_row: dict[str, Any] | None) -> list[str]:
    if not raw_row:
        return []
    return list((((raw_row.get("gateway_response") or {}).get("answer") or {}).get("citations") or []))


def make_bar_figure(
    path: Path,
    labels: list[str],
    values: list[float],
    title: str,
    ylabel: str,
    colors: list[str] | None = None,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    path.parent.mkdir(parents=True, exist_ok=True)
    del title
    bar_colors = colors or [MODE_COLORS_BY_LABEL.get(label, "#999999") for label in labels]
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(labels, values, color=bar_colors)
    ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    ax.set_ylim(0, max(values + [1]) * 1.15)
    ax.tick_params(axis="x", rotation=18)
    for label in ax.get_xticklabels():
        label.set_horizontalalignment("right")
    for idx, value in enumerate(values):
        ax.text(idx, value, f"{value:.2f}", ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=180)
    plt.close(fig)

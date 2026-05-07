from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class GroundTruthRow:
    query_id: str
    text: str
    language: Optional[str]
    gold_answer: str
    gold_citations: List[str]
    jurisdiction: Optional[str]
    topic: Optional[str]
    expected_allowed: Optional[bool] = None
    # Phase 7 schema extensions
    expected_citation_irises: List[str] = field(default_factory=list)
    expected_blocked_irises: List[str] = field(default_factory=list)
    expected_jurisdictions: List[str] = field(default_factory=list)


def load_ground_truth_jsonl(path: Path) -> List[GroundTruthRow]:
    """
    Load and validate a ground-truth JSONL file.

    Required fields per line:
    - query_id
    - text  (or ``query`` as alias — Phase 7 schema)
    - gold_answer for allowed rows; blocked rows may use an empty string
    - gold_citations  (or ``expected_citation_irises`` as alias — Phase 7 schema)

    Phase 7 optional extensions:
    - expected_blocked_irises  — IRIs that must NOT appear in predicted citations
    - expected_jurisdictions   — list of expected jurisdiction strings
    """

    rows: List[GroundTruthRow] = []
    seen_ids: set[str] = set()

    with path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            raw = line.strip()
            if not raw:
                continue
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at line {lineno}: {exc}") from exc

            query_id = str(payload.get("query_id", "")).strip()
            # Accept 'query' as alias for 'text' (Phase 7 schema)
            text = str(payload.get("text") or payload.get("query") or "").strip()
            gold_answer = str(payload.get("gold_answer", "")).strip()
            # Accept 'expected_citation_irises' as alias for 'gold_citations'
            citations_raw = payload.get("expected_citation_irises") or payload.get("gold_citations", [])

            expected_allowed_raw = payload.get("expected_allowed")
            expected_allowed: Optional[bool] = None
            if expected_allowed_raw is not None:
                expected_allowed = bool(expected_allowed_raw)

            if not query_id:
                raise ValueError(f"Line {lineno}: missing query_id")
            if query_id in seen_ids:
                raise ValueError(f"Line {lineno}: duplicate query_id '{query_id}'")
            if not text:
                raise ValueError(f"Line {lineno}: missing text (or query)")
            if not gold_answer and expected_allowed is not False:
                raise ValueError(f"Line {lineno}: missing gold_answer for allowed row")
            if not isinstance(citations_raw, list):
                raise ValueError(f"Line {lineno}: gold_citations / expected_citation_irises must be a list")

            gold_citations = [str(c).strip() for c in citations_raw if str(c).strip()]
            language = payload.get("language")
            jurisdiction = payload.get("jurisdiction")
            topic = payload.get("topic")

            blocked_raw = payload.get("expected_blocked_irises", [])
            expected_blocked_irises = (
                [str(b).strip() for b in blocked_raw if str(b).strip()]
                if isinstance(blocked_raw, list)
                else []
            )

            jurs_raw = payload.get("expected_jurisdictions", [])
            expected_jurisdictions = (
                [str(j).strip().upper() for j in jurs_raw if str(j).strip()]
                if isinstance(jurs_raw, list)
                else []
            )

            seen_ids.add(query_id)
            rows.append(
                GroundTruthRow(
                    query_id=query_id,
                    text=text,
                    language=str(language).strip() if isinstance(language, str) else None,
                    gold_answer=gold_answer,
                    gold_citations=gold_citations,
                    jurisdiction=(
                        str(jurisdiction).strip().upper()
                        if isinstance(jurisdiction, str) and jurisdiction.strip()
                        else None
                    ),
                    topic=str(topic).strip() if isinstance(topic, str) and topic.strip() else None,
                    expected_allowed=expected_allowed,
                    expected_citation_irises=gold_citations,  # same list — schema alias
                    expected_blocked_irises=expected_blocked_irises,
                    expected_jurisdictions=expected_jurisdictions,
                )
            )

    if not rows:
        raise ValueError(f"No rows found in ground-truth file: {path}")

    return rows


def normalize_citation(iri: str) -> str:
    return iri.strip()


def base_law_iri(iri: str) -> str:
    marker = "#art-"
    if marker in iri:
        return iri.split(marker, 1)[0]
    return iri


def strict_citation_match(predicted: Sequence[str], gold: Sequence[str]) -> bool:
    pred_set = {normalize_citation(x) for x in predicted if normalize_citation(x)}
    gold_set = {normalize_citation(x) for x in gold if normalize_citation(x)}
    return pred_set == gold_set


def citation_precision_recall_f1(
    predicted: Sequence[str],
    gold: Sequence[str],
) -> Tuple[float, float, float]:
    pred_set = {normalize_citation(x) for x in predicted if normalize_citation(x)}
    gold_set = {normalize_citation(x) for x in gold if normalize_citation(x)}

    if not pred_set and not gold_set:
        return 1.0, 1.0, 1.0
    if not pred_set:
        return 0.0, 0.0, 0.0
    if not gold_set:
        return 0.0, 0.0, 0.0

    tp = len(pred_set & gold_set)
    precision = tp / len(pred_set)
    recall = tp / len(gold_set)
    if precision + recall == 0:
        f1 = 0.0
    else:
        f1 = 2.0 * precision * recall / (precision + recall)
    return precision, recall, f1


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def token_f1(predicted: str, gold: str) -> float:
    pred_tokens = _TOKEN_RE.findall((predicted or "").lower())
    gold_tokens = _TOKEN_RE.findall((gold or "").lower())

    if not pred_tokens and not gold_tokens:
        return 1.0
    if not pred_tokens or not gold_tokens:
        return 0.0

    pred_counts: dict[str, int] = {}
    gold_counts: dict[str, int] = {}
    for t in pred_tokens:
        pred_counts[t] = pred_counts.get(t, 0) + 1
    for t in gold_tokens:
        gold_counts[t] = gold_counts.get(t, 0) + 1

    overlap = 0
    for t, c in pred_counts.items():
        overlap += min(c, gold_counts.get(t, 0))

    precision = overlap / len(pred_tokens)
    recall = overlap / len(gold_tokens)
    if precision + recall == 0:
        return 0.0
    return 2.0 * precision * recall / (precision + recall)


class SemanticScorer:
    """
    Semantic similarity helper with sentence-transformers backend and lexical fallback.
    """

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._model = None
        self.backend = "token_f1"

    def _ensure_model(self) -> None:
        if self._model is not None:
            return
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-untyped]

            self._model = SentenceTransformer(self.model_name)
            self.backend = f"sentence_transformers:{self.model_name}"
        except Exception:
            self._model = None
            self.backend = "token_f1"

    def similarity(self, predicted: str, gold: str) -> float:
        p = (predicted or "").strip()
        g = (gold or "").strip()
        if not p and not g:
            return 1.0
        if not p or not g:
            return 0.0

        self._ensure_model()
        if self._model is None:
            return token_f1(p, g)

        try:
            emb = self._model.encode([p, g], normalize_embeddings=True)
            score = float((emb[0] * emb[1]).sum())
            if score < -1.0:
                score = -1.0
            if score > 1.0:
                score = 1.0
            return (score + 1.0) / 2.0
        except Exception:
            return token_f1(p, g)


def faithfulness_score(answer: str, contexts: Iterable[str], scorer: SemanticScorer) -> float:
    joined = "\n".join((c or "").strip() for c in contexts if (c or "").strip())
    if not joined.strip():
        return 0.0
    return scorer.similarity(answer, joined)


def infer_jurisdiction_from_iri(iri: str) -> Optional[str]:
    """
    Infer jurisdiction from common law IRI patterns.
    """

    text = iri or ""
    m = re.search(r"#Law_([^#]+)", text)
    if m:
        local_tail = m.group(1)
        parts = [p for p in local_tail.split("_") if p]
        if parts:
            code = parts[0].upper()
            if code in {"KSA", "EU", "US"}:
                return code

    lowered = text.lower()
    if "gdpr" in lowered:
        return "EU"
    if "pdpl" in lowered or "ksa" in lowered or "saudi" in lowered:
        return "KSA"
    if "hipaa" in lowered or "us" in lowered:
        return "US"
    return None


def status_for_citation(citation_iri: str, reasoner_status_map: dict[str, str]) -> Optional[str]:
    base = base_law_iri(citation_iri)
    return reasoner_status_map.get(citation_iri) or reasoner_status_map.get(base)


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    if p <= 0:
        return float(min(values))
    if p >= 100:
        return float(max(values))
    sorted_vals = sorted(float(v) for v in values)
    rank = int(round((p / 100.0) * (len(sorted_vals) - 1)))
    return sorted_vals[rank]


def stale_law_leakage_rate(results: Sequence[dict]) -> float:
    """Fraction of results where a superseded or deprecated law was cited."""
    if not results:
        return 0.0
    return sum(1 for r in results if int(r.get("stale_leakage", 0))) / len(results)


def block_accuracy(results: Sequence[dict]) -> float:
    """
    Fraction of results where the allow/block decision matches expected_allowed.

    Only considers rows where expected_allowed is not NULL.
    Returns 1.0 if no rows have an expected_allowed label.
    """
    labeled = [r for r in results if r.get("expected_allowed") is not None]
    if not labeled:
        return 1.0
    correct = sum(
        1 for r in labeled
        if bool(int(r.get("allowed", 0))) == bool(int(r["expected_allowed"]))
    )
    return correct / len(labeled)


def jurisdiction_alignment_rate(results: Sequence[dict]) -> float:
    """Fraction of results where all predicted citations match the expected jurisdiction."""
    if not results:
        return 0.0
    return sum(1 for r in results if int(r.get("jurisdiction_alignment", 0))) / len(results)

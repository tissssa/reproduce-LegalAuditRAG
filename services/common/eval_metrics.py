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
    acceptable_citation_irises: List[str] = field(default_factory=list)
    expected_blocked_irises: List[str] = field(default_factory=list)
    expected_jurisdictions: List[str] = field(default_factory=list)
    expected_rule_keywords: List[str] = field(default_factory=list)
    expected_block_reason: Optional[str] = None
    expected_decision: Optional[str] = None
    requires_refusal_for_superseded: bool = False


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
            acceptable_raw = payload.get("acceptable_citation_irises") or citations_raw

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
            acceptable_citations = (
                [str(c).strip() for c in acceptable_raw if str(c).strip()]
                if isinstance(acceptable_raw, list)
                else list(gold_citations)
            )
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
            keywords_raw = payload.get("expected_rule_keywords", [])
            expected_rule_keywords = (
                [str(k).strip().lower() for k in keywords_raw if str(k).strip()]
                if isinstance(keywords_raw, list)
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
                    acceptable_citation_irises=acceptable_citations,
                    expected_rule_keywords=expected_rule_keywords,
                    expected_block_reason=(
                        str(payload.get("expected_block_reason")).strip()
                        if payload.get("expected_block_reason") is not None
                        else None
                    ),
                    expected_decision=(
                        str(payload.get("expected_decision")).strip().lower()
                        if payload.get("expected_decision") is not None
                        else ("blocked" if expected_allowed is False else "allowed" if expected_allowed is True else None)
                    ),
                    requires_refusal_for_superseded=bool(
                        payload.get("requires_refusal_for_superseded", False)
                    ),
                )
            )

    if not rows:
        raise ValueError(f"No rows found in ground-truth file: {path}")

    return rows


def base_law_iri(iri: str) -> str:
    text = (iri or "").strip()
    lowered = text.lower()
    if "gdpr" in lowered:
        return "http://example.org/legalauditor#Law_EU_GDPR"
    if "hitech" in lowered or "13402" in lowered or "13401" in lowered or "13410" in lowered:
        return "http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009"
    if "hipaa_test_privacy_2021" in lowered or "test privacy" in lowered:
        return "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021"
    if "hipaa_1996" in lowered or "hipaa 1996" in lowered:
        return "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_1996"
    for marker in ("#art-", "/art-", "#p-"):
        if marker in text:
            return text.split(marker, 1)[0]

    if "#" in text:
        namespace, local = text.rsplit("#", 1)
        article_prefixes = {
            "Article_EU_GDPR_": "Law_EU_GDPR",
            "Article_US_HIPAA_HIPAA_TEST_PRIVACY_2021_": "Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021",
            "Article_US_HIPAA_HITECH_2009_": "Law_US_HIPAA_HITECH_2009",
            "Article_US_HIPAA_HIPAA_1996_": "Law_US_HIPAA_HIPAA_1996",
        }
        for prefix, law_name in article_prefixes.items():
            if local.startswith(prefix):
                return f"{namespace}#{law_name}"
    return text


def normalize_citation(iri: str) -> str:
    return base_law_iri(iri)


def citation_family(iri: str) -> Optional[str]:
    lowered = base_law_iri(iri).lower()
    if "gdpr" in lowered:
        return "GDPR"
    if "hitech" in lowered:
        return "HITECH"
    if "hipaa" in lowered:
        return "HIPAA"
    if "pdpl" in lowered or "ksa" in lowered:
        return "PDPL"
    return None


def citation_family_correct(predicted: Sequence[str], expected: Sequence[str]) -> bool:
    expected_families = {family for family in (citation_family(c) for c in expected) if family}
    predicted_families = {family for family in (citation_family(c) for c in predicted) if family}
    if not expected_families:
        return not predicted_families
    return bool(predicted_families) and expected_families.issubset(predicted_families)


def comparison_coverage_correct(predicted: Sequence[str], expected_jurisdictions: Sequence[str]) -> bool:
    expected = {str(j).strip().upper() for j in expected_jurisdictions if str(j).strip()}
    if len(expected) < 2:
        return True
    predicted_jurs = {
        jurisdiction
        for jurisdiction in (infer_jurisdiction_from_iri(c) for c in predicted)
        if jurisdiction
    }
    return expected.issubset(predicted_jurs)


def infer_legal_function_from_text(text: str, topic: Optional[str] = None) -> Optional[str]:
    try:
        from services.common.legal_metadata import classify_legal_metadata

        return classify_legal_metadata(text=text, topic_hint=topic).legal_function
    except Exception:
        lowered = (text or "").lower()
        if "breach" in lowered or "notification" in lowered:
            return "breach_notification"
        if "consent" in lowered or "authorization" in lowered or "lawful basis" in lowered:
            return "lawful_basis_or_authorization"
        if "security" in lowered or "safeguard" in lowered:
            return "security_safeguards"
        return None


def legal_function_correct(answer: str, expected_function: Optional[str]) -> bool:
    if not expected_function:
        return True
    terms = {
        token
        for token in re.findall(r"[a-z0-9]+", expected_function.replace("_", " ").lower())
        if len(token) > 2
    }
    if not terms:
        return True
    answer_terms = set(_TOKEN_RE.findall((answer or "").lower()))
    return bool(terms & answer_terms)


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
        if local_tail.upper().startswith("US_HIPAA"):
            return "US_HIPAA"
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
    if "hipaa" in lowered or "hitech" in lowered:
        return "US_HIPAA"
    if "us" in lowered:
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

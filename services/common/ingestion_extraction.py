from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from services.common.ontology_config import (
    JURISDICTION_KEYWORDS,
    TOPIC_KEYWORDS,
)


@dataclass(frozen=True)
class ExtractedArticle:
    """
    Lightweight representation of an article or section extracted from
    a raw legal document.
    """

    country_code: str
    law_id: str
    article_number: str
    title: str
    text: str
    topics: List[str]


@dataclass(frozen=True)
class ExtractedLaw:
    """
    Lightweight representation of a law with one or more articles.

    Optional lifecycle dates are represented as ISO date strings (YYYY-MM-DD)
    so they can be mapped directly onto xsd:date values in the ontology.
    """

    country_code: str
    law_id: str
    title: str
    articles: List[ExtractedArticle]
    effective_date: Optional[str] = None
    expiry_date: Optional[str] = None
    lifecycle_status: Optional[str] = None
    superseded_by_law_ids: List[str] = field(default_factory=list)


def detect_jurisdiction(text: str, hint: Optional[str] = None) -> str:
    """
    Infer a jurisdiction code from a hint or from the text contents.

    - If `hint` is provided, it is normalised and returned when known.
    - Otherwise, the text is scanned for known jurisdiction keywords.
    - Falls back to 'UNK' when nothing matches.
    """

    if hint:
        code = hint.strip().upper()
        if code in {"KSA", "EU", "US", "US_HIPAA"}:
            return code

    lowered = text.lower()
    for keyword, code in JURISDICTION_KEYWORDS.items():
        if keyword in lowered:
            return code

    return "UNK"


def detect_topics(text: str) -> List[str]:
    """
    Infer topic codes from the text contents using the shared keyword map.
    """

    lowered = text.lower()
    found: List[str] = []
    for keyword, code in TOPIC_KEYWORDS.items():
        if keyword in lowered and code not in found:
            found.append(code)
    return found


def _normalise_newlines(raw_text: str) -> str:
    """
    Normalise different newline conventions to Unix-style ``\\n``.

    Many source files (including PDPL) use ``\\r`` without ``\\n``; normalising
    ensures article heading detection works consistently.
    """

    # First collapse CRLF, then standalone CR.
    return raw_text.replace("\r\n", "\n").replace("\r", "\n")


_TOC_CUE_RE = re.compile(r"\btable\s+of\s+contents\b", re.IGNORECASE)
_TOC_ENTRY_LINE_RE = re.compile(
    r"^\s*[`'\"\[]*(?:Sec\.|Art\.)\s+\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?)*\b",
    re.MULTILINE,
)
_SUBSTANTIVE_SECTION_TEXT_RE = re.compile(
    r"\b(?:shall|must|may|means|requires?|applies|is\s+amended|in\s+general)\b|"
    r"(?:^|\n)\s*\([a-z]\)\s+",
    re.IGNORECASE,
)
_LOWERCASE_ROMAN_RE = re.compile(r"^[ivxlcdm]+$")
_CROSS_REFERENCE_SUFFIX_RE = re.compile(
    r"^(?:[,;:]|\([a-z0-9]+\)|and\b|or\b|as\b|in\s+so\s+far\b)",
    re.IGNORECASE,
)
_CROSS_REFERENCE_BODY_RE = re.compile(
    r"^\s*(?:\(\d+\)\s+and\b|\([a-z]\)\s+and\b|[,;:]|and\b|or\b)",
    re.IGNORECASE,
)


def _looks_like_toc_article_candidate(
    *,
    header_prefix: str,
    body: str,
    preceding_text: str,
) -> bool:
    """
    Return True for article/section markers that are table-of-contents entries.

    HIPAA-style public laws often list ``Sec. 101. ...`` entries before the
    real ``SEC. 101. ...`` body. Treating both as articles creates duplicate
    ontology IRIs, so we conservatively drop abbreviated TOC entries only when
    they appear in a nearby table-of-contents region.
    """

    if not re.match(r"^(?:Sec\.|Art\.)\s+", header_prefix.strip()):
        return False
    if not _TOC_CUE_RE.search(preceding_text[-2000:]):
        return False

    stripped_body = (body or "").strip()
    if not stripped_body:
        return True

    toc_entry_count = len(_TOC_ENTRY_LINE_RE.findall(stripped_body))
    if toc_entry_count >= 2 and len(stripped_body) < 1500:
        return True
    if len(stripped_body) < 300 and not _SUBSTANTIVE_SECTION_TEXT_RE.search(stripped_body):
        return True
    return False


def _looks_like_cross_reference_article_candidate(
    *,
    number: str,
    header_prefix: str,
    header_suffix: str,
    body: str,
) -> bool:
    """
    Return True for inline references that line wrapping made look like headings.

    EU PDFs often wrap references such as ``Article 33(1) and (2)`` across
    lines. The generic heading regex can then see ``Article 33`` as a new
    article and corrupt the real article during deduplication.
    """

    if not re.match(r"^(?:Article|Art\.)\s+", header_prefix.strip(), re.IGNORECASE):
        return False

    stripped_number = (number or "").strip()
    if _LOWERCASE_ROMAN_RE.match(stripped_number) and stripped_number != stripped_number.upper():
        return True

    suffix = (header_suffix or "").strip()
    if suffix and _CROSS_REFERENCE_SUFFIX_RE.match(suffix):
        return True

    stripped_body = (body or "").strip()
    if not suffix and stripped_body and _CROSS_REFERENCE_BODY_RE.match(stripped_body):
        return True

    return False


def _split_articles(raw_text: str) -> List[tuple[str, str, Optional[str], str]]:
    """
    Split a text into (article_number, heading_title, article_text) triples.

    Articles are detected using common heading patterns (after normalising
    newlines to ``\\n``):
    - "Article 1", "Art. 1", "Article 5 - Principles...", "Article 5 – Principles..."
    - "Section 1", "Sec. 1"
    - "المادة 1" (Arabic)

    If no headings are found, the entire document is treated as a single
    article "1".
    """

    normalised = _normalise_newlines(raw_text)

    pattern = re.compile(
        r"^[''\''\"«]*(?P<header_prefix>(?:Article|Art\.|Section|Sec\.|§|المادة)\s+"
        r"(?P<num>(?:\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?)*(?:\([a-z]\))?|[IVXLCDM]+)))"
        r"(?:\s*(?:[-–—]\s*)?(?P<header_suffix>[^\n]+))?[ \t]*\n",
        re.IGNORECASE | re.MULTILINE,
    )
    # HIPAA/US-style hierarchy markers
    hierarchy_pattern = re.compile(
        r"^(?P<h_type>TITLE|PART|SUBPART|SUBTITLE)\s+(?P<h_num>[IVX\d]+)(?:\s*(?:[-–—]\s*)?(?P<h_title>[^\n]+))?[ \t]*\n",
        re.IGNORECASE | re.MULTILINE,
    )

    # We merge both patterns to find all structure-defining headers in order.
    # We'll use a single pass to track the current hierarchy state.
    all_markers = []
    for m in pattern.finditer(normalised):
        all_markers.append(('article', m))
    for m in hierarchy_pattern.finditer(normalised):
        all_markers.append(('hierarchy', m))
    
    # Sort by start position
    all_markers.sort(key=lambda x: x[1].start())

    if not all_markers:
        stripped = normalised.strip()
        if not stripped:
            return []
        # No explicit headings; treat whole document as a single article.
        return [("1", "Article 1", None, stripped)]

    parts: List[tuple[str, str, Optional[str], str]] = []
    current_titles: Dict[str, str] = {} # Tracks TITLE, PART, etc.
    
    article_matches = [m for t, m in all_markers if t == 'article']

    for idx, (m_type, match) in enumerate(all_markers):
        if m_type == 'hierarchy':
            h_type = match.group("h_type").upper()
            h_num = match.group("h_num")
            h_title = (match.group("h_title") or "").strip()
            current_titles[h_type] = f"{h_type} {h_num}{' - ' + h_title if h_title else ''}"
            # Clear sub-hierarchies when a parent changes
            if h_type == "TITLE": 
                current_titles.pop("PART", None)
                current_titles.pop("SUBPART", None)
            elif h_type == "PART":
                current_titles.pop("SUBPART", None)
            continue

        # It's an article/section
        number = match.group("num").rstrip(".")
        header_prefix = match.group("header_prefix").strip()
        header_suffix = (match.group("header_suffix") or "").strip()
        
        # Build hierarchical heading
        prefix_parts = []
        if "TITLE" in current_titles: prefix_parts.append(current_titles["TITLE"])
        if "PART" in current_titles: prefix_parts.append(current_titles["PART"])

        # Detect if the header_suffix is actually article body content rather
        # than a descriptive title.  Common patterns: "1- ...", "(1) ...",
        # "(a) ...", numbered items that belong to the article body.
        suffix_is_body = False
        if header_suffix and re.match(
            r"^(?:\d+[-.)]\s|[\(\[](?:\d+|[a-z])[\)\]]\s)", header_suffix
        ):
            suffix_is_body = True

        heading = header_prefix
        if header_suffix and not suffix_is_body:
            heading = f"{heading} - {header_suffix}"
            
        if prefix_parts:
            heading = f"{' > '.join(prefix_parts)} > {heading}"

        start = match.end()
        # Find the next marker of any type to determine the end of this block
        end = all_markers[idx + 1][1].start() if idx + 1 < len(all_markers) else len(normalised)
        body = normalised[start:end].strip()

        # Prepend the suffix to the body when it contains article content.
        if suffix_is_body:
            body = f"{header_suffix}\n{body}" if body else header_suffix
        
        preceding_text = normalised[max(0, match.start() - 2000) : match.start()]
        if _looks_like_toc_article_candidate(
            header_prefix=header_prefix,
            body=body,
            preceding_text=preceding_text,
        ):
            continue
        if _looks_like_cross_reference_article_candidate(
            number=number,
            header_prefix=header_prefix,
            header_suffix=header_suffix,
            body=body,
        ):
            continue

        inferred_title: Optional[str] = None
        for line in body.split("\n"):
            candidate = line.strip()
            if candidate:
                inferred_title = candidate
                break
        parts.append((number, heading, inferred_title, body))
    return parts


def _detect_law_title(raw_text: str) -> Optional[str]:
    """
    Infer a law title from the text when possible.

    Heuristic: take the first non-empty line that appears before the first
    recognised article/section heading. For PDPL-style texts this picks up
    \"Personal Data Protection Law\" as the title.
    """

    normalised = _normalise_newlines(raw_text)

    pattern = re.compile(
        r"^(?P<header>(?:Article|Art\.|Section|Sec\.|المادة)\s+"
        r"(?P<num>\d+)[^\n]*)\n",
        re.IGNORECASE | re.MULTILINE,
    )
    first_match = next(pattern.finditer(normalised), None)
    if first_match is None:
        return None

    prefix = normalised[: first_match.start()].strip()
    if not prefix:
        return None

    # Use the first non-empty line as the title.
    for line in prefix.split("\n"):
        candidate = line.strip()
        if candidate:
            return candidate
    return None


def extract_laws_and_articles(
    text: str,
    jurisdiction_hint: Optional[str] = None,
    law_id: str = "INGESTED_LAW",
) -> List[ExtractedLaw]:
    """
    Extract a minimal law/article structure from raw text.

    This helper is intentionally simple and deterministic so that tests can
    reason about its behaviour across jurisdictions. It:
    - infers a country code from the hint/text,
    - derives topics per article and at law level,
    - splits text into articles using "Article <number>" headings.
    """

    if not text.strip():
        return []

    country_code = detect_jurisdiction(text, jurisdiction_hint)
    article_parts = _split_articles(text)
    articles: List[ExtractedArticle] = []

    for number, heading, inferred_title, body in article_parts:
        article_topics = detect_topics(body or heading)
        title = heading or inferred_title or f"Article {number}"
        articles.append(
            ExtractedArticle(
                country_code=country_code,
                law_id=law_id,
                article_number=number,
                title=title,
                text=body,
                topics=article_topics,
            )
        )

    if not articles:
        return []

    if law_id.upper() == "GDPR":
        law_title = "General Data Protection Regulation (GDPR)"
    else:
        law_title = _detect_law_title(text) or "Ingested Law"
    return [
        ExtractedLaw(
            country_code=country_code,
            law_id=law_id,
            title=law_title,
            articles=articles,
        )
    ]


_AMENDMENT_CUE_RE = re.compile(
    r"\b(amends|supersedes|replaces|repeals|as\s+amended\s+by)\b",
    re.IGNORECASE,
)

_KNOWN_LAW_REFS: List[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bHIPAA\b", re.IGNORECASE), "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_1996"),
    (re.compile(r"\bHITECH\b", re.IGNORECASE), "http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009"),
    (re.compile(r"\bGDPR\b", re.IGNORECASE), "http://example.org/legalauditor#Law_EU_GDPR_2016"),
    (re.compile(r"\bPDPL\b", re.IGNORECASE), "http://example.org/legalauditor#Law_KSA_PDPL_2023"),
]


def detect_amendment_superseded_iris(text: str) -> List[str]:
    """
    Scan text for amendment cue words and return IRIs of known laws mentioned
    within a 200-character window around each cue.

    Returns an empty list when no cues or no recognised law references are found.
    """
    if not _AMENDMENT_CUE_RE.search(text):
        return []
    superseded: List[str] = []
    for cue_match in _AMENDMENT_CUE_RE.finditer(text):
        window_start = max(0, cue_match.start() - 50)
        window_end = min(len(text), cue_match.end() + 200)
        window = text[window_start:window_end]
        for ref_pattern, iri in _KNOWN_LAW_REFS:
            if ref_pattern.search(window) and iri not in superseded:
                superseded.append(iri)
    return superseded


__all__ = [
    "ExtractedArticle",
    "ExtractedLaw",
    "detect_jurisdiction",
    "detect_topics",
    "extract_laws_and_articles",
    "detect_amendment_superseded_iris",
]

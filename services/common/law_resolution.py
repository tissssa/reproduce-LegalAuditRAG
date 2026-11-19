from __future__ import annotations

"""
Helpers to resolve law IRIs from natural-language references.

The initial implementation focuses on robust handling of the KSA Personal Data
Protection Law (PDPL) while keeping the API generic enough to extend later.
"""

from typing import List, Optional

from services.common.ontology_config import law_iri


def resolve_law_iris_from_query(
    user_query: str,
    jurisdiction: Optional[str],
) -> List[str]:
    """
    Resolve likely law IRIs mentioned in a user query.

    For now this uses simple keyword-based rules:
    - KSA + "personal data protection law" → Law_KSA_PDPL_2023.

    The return value is a list to allow future expansion to multiple matches.
    """

    normalized = user_query.lower()
    juris = (jurisdiction or "").upper()

    law_iris: List[str] = []

    if "personal data protection law" in normalized or "pdpl" in normalized:
        if juris in {"KSA", ""}:
            candidates = ["PDPL_2026", "PDPL_2023", "PDPL"]
            for candidate in candidates:
                iri = law_iri("KSA", candidate)
                if iri not in law_iris:
                    law_iris.append(iri)

    if ("general data protection regulation" in normalized) or ("gdpr" in normalized):
        if juris in {"EU", ""}:
            law_iris.append(law_iri("EU", "GDPR"))

    if "hitech" in normalized:
        if juris in {"US_HIPAA", "US", ""}:
            iri = law_iri("US_HIPAA", "HITECH_2009")
            if iri not in law_iris:
                law_iris.append(iri)

    if (
        "45 cfr 164" in normalized
        or "45 c.f.r. 164" in normalized
        or "privacy rule" in normalized
        or "security rule" in normalized
        or "hipaa" in normalized
        or "health insurance portability" in normalized
    ):
        if juris in {"US_HIPAA", "US", ""}:
            iri = law_iri("US_HIPAA", "HIPAA_CFR_164")
            if iri not in law_iris:
                law_iris.append(iri)

    if "hipaa 1996" in normalized or "original 1996" in normalized or "public law 104" in normalized:
        if juris in {"US_HIPAA", "US", ""}:
            iri = law_iri("US_HIPAA", "HIPAA_1996")
            if iri not in law_iris:
                law_iris.append(iri)

    return law_iris


__all__ = ["resolve_law_iris_from_query"]

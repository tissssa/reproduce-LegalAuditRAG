from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

BASE_IRI = "http://example.org/legalauditor#"


@dataclass(frozen=True)
class Jurisdiction:
  code: str
  label: str

  @property
  def iri(self) -> str:
    return f"{BASE_IRI}{self.code}"


@dataclass(frozen=True)
class Topic:
  code: str
  label: str

  @property
  def iri(self) -> str:
    return f"{BASE_IRI}{self.code}"


JURISDICTIONS: Dict[str, Jurisdiction] = {
  "KSA": Jurisdiction(code="KSA", label="Kingdom of Saudi Arabia"),
  "EU": Jurisdiction(code="EU", label="European Union"),
  "US": Jurisdiction(code="US", label="United States"),
  "US_HIPAA": Jurisdiction(code="US_HIPAA", label="US HIPAA"),
}

TOPICS: Dict[str, Topic] = {
  "DataPrivacy": Topic(code="DataPrivacy", label="Data Privacy"),
  "CrossBorderTransfer": Topic(code="CrossBorderTransfer", label="Cross-border Transfer"),
  "HealthPrivacy": Topic(code="HealthPrivacy", label="Health Data Privacy"),
  "InsurancePortability": Topic(code="InsurancePortability", label="Insurance Portability"),
  "FraudPrevention": Topic(code="FraudPrevention", label="Fraud & Abuse Prevention"),
  "DataRights": Topic(code="DataRights", label="Data Subject Rights"),
  "DataBreach": Topic(code="DataBreach", label="Data Breach Notification"),
  "Consent": Topic(code="Consent", label="Consent Requirements"),
}

TOPIC_KEYWORDS: Dict[str, str] = {
  "data sharing": "DataPrivacy",
  "personal data": "DataPrivacy",
  "data privacy": "DataPrivacy",
  "privacy": "DataPrivacy",
  "data minimisation": "DataPrivacy",
  "data minimization": "DataPrivacy",
  "lawful basis": "DataPrivacy",
  "consent": "Consent",
  "data breach": "DataBreach",
  "transfer": "CrossBorderTransfer",
  "cross-border": "CrossBorderTransfer",
  "cross border": "CrossBorderTransfer",
  "international transfer": "CrossBorderTransfer",
  "third country": "CrossBorderTransfer",
  "standard contractual clauses": "CrossBorderTransfer",
  "dpia": "DataPrivacy",
  "impact assessment": "DataPrivacy",
  "right to be informed": "DataRights",
  "right to access": "DataRights",
  "right to request": "DataRights",
  "health insurance": "HealthPrivacy",
  "health data": "HealthPrivacy",
  "protected health information": "HealthPrivacy",
  "phi": "HealthPrivacy",
  "covered entity": "HealthPrivacy",
  "business associate": "HealthPrivacy",
  "portability": "InsurancePortability",
  "fraud": "FraudPrevention",
  "abuse": "FraudPrevention",
  # HIPAA-specific keywords
  "hipaa": "HealthPrivacy",
  "administrative simplification": "HealthPrivacy",
  "medical record": "HealthPrivacy",
  "minimum necessary": "HealthPrivacy",
  "notice of privacy": "HealthPrivacy",
  "security rule": "HealthPrivacy",
  "privacy rule": "HealthPrivacy",
  "authorization": "Consent",
  "preexisting condition": "InsurancePortability",
  "pre-existing condition": "InsurancePortability",
  "health care fraud": "FraudPrevention",
}

_JURISDICTION_MANUAL_OVERRIDES: Dict[str, str] = {
  "kingdom of saudi arabia": "KSA",
  "saudi arabia": "KSA",
  "general data protection regulation": "EU",
  "eu gdpr": "EU",
  "european union": "EU",
  "europe": "EU",
  "health insurance portability": "US_HIPAA",
  "accountability act": "US_HIPAA",
  "42 usc": "US_HIPAA",
  "usa": "US",
  "united states": "US",
}


def _build_jurisdiction_keywords() -> Dict[str, str]:
    try:
        from services.common.legal_metadata import LAW_PROFILES  # noqa: PLC0415
        result: Dict[str, str] = {
            alias.lower(): profile.jurisdiction
            for profile in LAW_PROFILES
            for alias in profile.jurisdiction_aliases
        }
    except ImportError:
        result = {}
    result.update(_JURISDICTION_MANUAL_OVERRIDES)
    return result


JURISDICTION_KEYWORDS: Dict[str, str] = _build_jurisdiction_keywords()


def law_local_name(country_code: str, law_id: str) -> str:
  """
  Build a deterministic local name for a Law individual.

  Example: :Law_KSA_2023_PDPL
  """

  return f"Law_{country_code}_{law_id}"


def law_iri(country_code: str, law_id: str) -> str:
  return f"{BASE_IRI}{law_local_name(country_code, law_id)}"


def article_local_name(country_code: str, law_id: str, article_number: str) -> str:
  """
  Build a deterministic local name for an Article individual.

  Example: :Article_KSA_2023_PDPL_12
  """

  return f"Article_{country_code}_{law_id}_{article_number}"


def article_iri(country_code: str, law_id: str, article_number: str) -> str:
  return f"{BASE_IRI}{article_local_name(country_code, law_id, article_number)}"


__all__ = [
  "BASE_IRI",
  "Jurisdiction",
  "Topic",
  "JURISDICTIONS",
  "TOPICS",
  "TOPIC_KEYWORDS",
  "JURISDICTION_KEYWORDS",
  "law_local_name",
  "law_iri",
  "article_local_name",
  "article_iri",
]

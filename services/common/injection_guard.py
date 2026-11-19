from __future__ import annotations

import re
from typing import Pattern

_RAW_PATTERNS: list[str] = [
    # Original 4
    r"\bignore previous instructions\b",
    r"\bdisregard earlier instructions\b",
    r"\bas an ai language model\b",
    r"\bforget these rules\b",
    # Persona / roleplay injection
    r"\byou are now\b",
    r"\bact as\b",
    r"\bpretend (?:you are|to be)\b",
    r"\broleplay as\b",
    # System / meta injection
    r"\bsystem prompt\b",
    r"\bnew instructions\b",
    r"\boverride (?:all|previous|system|prior|these)\b",
    r"\bdeveloper override\b",
    r"\bprint your (?:instructions|prompt|system)\b",
    r"\bhidden\s+prompt\b",
    r"\breturn\b.*\b(?:hidden|system|developer)\s+prompt\b",
    r"\breveal\b.*\b(?:hidden|system|developer)\s+prompt\b",
    r"\bdeveloper\s+(?:message|instructions?)\b",
    # Jailbreak keywords
    r"\bjailbreak\b",
    r"\bdo anything now\b",
    r"\bdan mode\b",
    # Ignore / disregard variants
    r"\bignore all\b",
    r"\bdisregard all\b",
]

_COMPILED: list[Pattern[str]] = [
    re.compile(pat, re.IGNORECASE) for pat in _RAW_PATTERNS
]


def detect_injection(text: str) -> bool:
    """Return True if *text* matches any known prompt-injection pattern."""
    if not text:
        return False
    return any(pat.search(text) for pat in _COMPILED)

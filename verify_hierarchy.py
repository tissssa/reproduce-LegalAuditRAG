import re
import sys
from typing import List, Optional, Dict

def _normalise_newlines(raw_text: str) -> str:
    return raw_text.replace("\r\n", "\n").replace("\r", "\n")

def _split_articles(raw_text: str) -> List[tuple[str, str, Optional[str], str]]:
    normalised = _normalise_newlines(raw_text)

    pattern = re.compile(
        r"^[''\"«]*(?P<header_prefix>(?:Article|Art\.|Section|Sec\.|§|المادة)\s+"
        r"(?P<num>[\d\w.-]+(?:\([a-z]\))?))(?:\s*(?:[-–—]\s*)?(?P<header_suffix>[^\n]+))?[ \t]*\n",
        re.IGNORECASE | re.MULTILINE,
    )
    hierarchy_pattern = re.compile(
        r"^(?P<h_type>TITLE|PART|SUBPART|SUBTITLE)\s+(?P<h_num>[IVX\d]+)(?:\s*(?:[-–—]\s*)?(?P<h_title>[^\n]+))?[ \t]*\n",
        re.IGNORECASE | re.MULTILINE,
    )

    all_markers = []
    for m in pattern.finditer(normalised):
        all_markers.append(('article', m))
    for m in hierarchy_pattern.finditer(normalised):
        all_markers.append(('hierarchy', m))
    
    all_markers.sort(key=lambda x: x[1].start())

    if not all_markers:
        stripped = normalised.strip()
        if not stripped:
            return []
        return [("1", "Article 1", None, stripped)]

    parts: List[tuple[str, str, Optional[str], str]] = []
    current_titles: Dict[str, str] = {}
    
    for idx, (m_type, match) in enumerate(all_markers):
        if m_type == 'hierarchy':
            h_type = match.group("h_type").upper()
            h_num = match.group("h_num")
            h_title = (match.group("h_title") or "").strip()
            current_titles[h_type] = f"{h_type} {h_num}{' - ' + h_title if h_title else ''}"
            if h_type == "TITLE": 
                current_titles.pop("PART", None)
                current_titles.pop("SUBPART", None)
            elif h_type == "PART":
                current_titles.pop("SUBPART", None)
            continue

        number = match.group("num")
        header_prefix = match.group("header_prefix").strip()
        header_suffix = (match.group("header_suffix") or "").strip()
        
        prefix_parts = []
        if "TITLE" in current_titles: prefix_parts.append(current_titles["TITLE"])
        if "PART" in current_titles: prefix_parts.append(current_titles["PART"])
        
        heading = header_prefix
        if header_suffix:
            heading = f"{heading} - {header_suffix}"
            
        if prefix_parts:
            heading = f"{' > '.join(prefix_parts)} > {heading}"

        start = match.end()
        end = all_markers[idx + 1][1].start() if idx + 1 < len(all_markers) else len(normalised)
        body = normalised[start:end].strip()
        
        inferred_title: Optional[str] = None
        for line in body.split("\n"):
            candidate = line.strip()
            if candidate:
                inferred_title = candidate
                break
        parts.append((number, heading, inferred_title, body))
    return parts

# Test Cases
if __name__ == "__main__":
    test_text = """
TITLE I - HEALTH CARE ACCESS
PART 1 - PORTABILITY
Section 101 - Through ERISA
Some text here.
Sec. 102 - Through PHSA
Other text.
TITLE II - PREVENTING FRAUD
PART 1 - FRAUD AND ABUSE
Sec. 201. Fraud
Fraud content.
"""
    results = _split_articles(test_text)
    
    expected = [
        ("101", "TITLE I - HEALTH CARE ACCESS > PART 1 - PORTABILITY > Section 101 - Through ERISA"),
        ("102", "TITLE I - HEALTH CARE ACCESS > PART 1 - PORTABILITY > Sec. 102 - Through PHSA"),
        ("201.", "TITLE II - PREVENTING FRAUD > PART 1 - FRAUD AND ABUSE > Sec. 201. - Fraud")
    ]
    
    for i, (num, heading) in enumerate(expected):
        res_num, res_heading, _, _ = results[i]
        assert res_num == num, f"Expected {num}, got {res_num}"
        assert res_heading == heading, f"Expected {heading}, got {res_heading}"
        sys.stdout.buffer.write(f"OK: {res_heading}\n".encode('utf-8'))

    sys.stdout.buffer.write(b"\nAll Verification Tests Passed!\n")

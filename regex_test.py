import re
import sys

# Enhanced regex candidate
pattern = re.compile(
    r"^[''\"«]*(?P<header_prefix>(?:Article|Art\.|Section|Sec\.|§|المادة)\s+(?P<num>[\d\w.-]+(?:\([a-z]\))?))"
    r"(?:\s*(?:[-–—]\s*)?(?P<header_suffix>[^\n]+))?[ \t]*\n",
    re.IGNORECASE | re.MULTILINE
)

test_cases = [
    "Article 1\nText",
    "Art. 5 - Principles...\nText",
    "Section 1\nText",
    "Sec. 101.\nText",
    "المادة 1\nText",
    "''Sec. 701.\nText",
    "§ 1320d-1\nText",
    "Section 2701(a)\nText"
]

header = f"{'Input':<25} | {'Match?':<6} | {'Num':<10} | {'Heading'}\n"
header += "-" * 60 + "\n"
sys.stdout.buffer.write(header.encode('utf-8'))

for tc in test_cases:
    m = pattern.search(tc)
    if m:
        num = m.group("num")
        header_prefix = m.group("header_prefix").strip()
        header_suffix = (m.group("header_suffix") or "").strip()
        heading = header_prefix
        if header_suffix:
            heading = f"{heading} - {header_suffix}"
        line = f"{tc.splitlines()[0]:<25} | {'YES':<6} | {num:<10} | {heading}\n"
        sys.stdout.buffer.write(line.encode('utf-8'))
    else:
        line = f"{tc.splitlines()[0]:<25} | {'NO':<6} | {'N/A':<10} | N/A\n"
        sys.stdout.buffer.write(line.encode('utf-8'))

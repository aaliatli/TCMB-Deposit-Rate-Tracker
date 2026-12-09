from __future__ import annotations

import re
from dataclasses import asdict, dataclass

MONTHS = "Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|Ağustos|Eylül|Ekim|Kasım|Aralık"
DATE_PATTERNS = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{4}\b"),
    re.compile(rf"\b\d{{1,2}}\s+(?:{MONTHS})(?:\s+\d{{4}})?", re.IGNORECASE),
    re.compile(rf"(?:{MONTHS})\s+\d{{4}}", re.IGNORECASE),
]
NUM_RE = re.compile(r"(?<![\w.,])(?:[-+−–]?\d{1,3}(?:\.\d{3})+(?:,\d+)?|[-+−–]?\d+(?:[.,]\d+)?)(?![\d])")
STRUCTURAL = {0, 1, 2, 3, 4, 6, 8, 12, 13, 26, 52, 100}
SECTION_NUM_RE = re.compile(r"^\s*(?:#+\s*)?\d+[.)]\s", re.MULTILINE)


@dataclass
class NumberCheck:
    raw: str
    value: float
    grounded: bool
    context: str


def parse_number(tok: str) -> float:
    neg = tok[0] in "-−–"
    tok = tok.lstrip("+-−–")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", tok):
        tok = tok.replace(".", "").replace(",", ".")
    else:
        tok = tok.replace(",", ".")
    v = float(tok)
    return -v if neg else v


def flatten_numbers(obj, out: set[float] | None = None) -> set[float]:
    out = set() if out is None else out
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            flatten_numbers(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            flatten_numbers(v, out)
    return out


def allowed_values(facts: dict) -> set[float]:
    base = flatten_numbers(facts)
    allowed = set()
    for v in base:
        for x in (v, v / 100, v * 100):
            allowed.add(round(x, 4))
            allowed.add(round(abs(x), 4))
    return allowed


def _is_grounded(v: float, allowed: set[float]) -> bool:
    av = abs(v)
    if av in STRUCTURAL:
        return True
    tol = max(0.011, av * 0.005) if av < 1000 else av * 0.005
    return any(abs(av - abs(a)) <= tol for a in allowed)


def validate(text: str, facts: dict) -> dict:
    allowed = allowed_values(facts)
    scrub = text
    for pat in DATE_PATTERNS:
        scrub = pat.sub(lambda m: " " * len(m.group()), scrub)
    scrub = SECTION_NUM_RE.sub(lambda m: " " * len(m.group()), scrub)

    checks: list[NumberCheck] = []
    for m in NUM_RE.finditer(scrub):
        try:
            v = parse_number(m.group())
        except ValueError:
            continue
        s, e = m.span()
        ctx = text[max(0, s - 30): min(len(text), e + 30)].replace("\n", " ")
        checks.append(NumberCheck(m.group(), v, _is_grounded(v, allowed), ctx))

    bad = [c for c in checks if not c.grounded]
    return {
        "passed": not bad,
        "numbers_checked": len(checks),
        "grounded": len(checks) - len(bad),
        "ungrounded": [asdict(c) for c in bad],
    }

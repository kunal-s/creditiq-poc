"""Finding numbers in answer text, and the unit arithmetic the tools and the check share (plan 5.8).

Read: 1.34, 1,23,456.78 and 41,00,000 (Indian grouping), -1.2 and (1.2), with %, x, times, cr, crore, lakh, lac, L,
₹, Rs, Rs., INR, days. Not read: years and periods (2025, FY2025, FY25, AY2026-27, 2025-26, Q1, H1), dates
(30-09-2026, 30 Sep 2026, Sep 2026, 2026-09), ordinals (1st), D-numbers, R-ids, case ids, and list counters at the
start of a line. Numbers written as words are not read."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CRORE = Decimal(10_000_000)
LAKH = Decimal(100_000)
MONEY_UNITS = {"cr": CRORE, "lakh": LAKH, "rupee": Decimal(1), "thousand": Decimal(1000)}

_MONTH_NAMES = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
                r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_MONTHS = _MONTH_NAMES + r"\b\.?"     # whole month words only: "margin 12" is not March 2012
# A month name that ends a list before another month: "January, " / "February and " / "February, and ".
_LISTED_MONTH = re.compile(r"(?i)\b(" + _MONTH_NAMES + r")\b\.?(?=\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)$)")
_SKIP = [
    re.compile(r"(?i)\b(?:FY|AY|F\.Y\.|A\.Y\.)\s?'?\d{2,4}(?:\s?[-–/]\s?\d{2,4})?"),
    re.compile(r"(?i)\b(?:Q[1-4]|H[12])\b"),
    re.compile(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"),
    re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b"),
    re.compile(r"(?i)\b\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTHS + r",?\s+\d{2,4}\b"),
    re.compile(r"(?i)\b" + _MONTHS + r"\s?[-–']?\s?\d{2,4}\b"),
    re.compile(r"\b(?:19|20)\d{2}\s?[-–/]\s?\d{2,4}\b"),
    re.compile(r"(?i)\b\d+(?:st|nd|rd|th)\b"),
    re.compile(r"\b[DR]\d{1,3}\b"),
    # The name of a return, form or section ("GSTR-3B", "ITR-4", "Form 26AS", "Section 44AD"), not a figure.
    re.compile(r"(?i)\b(?:GSTR|ITR|Form|Section)\s?[-–]?\s?\d{1,3}[A-Z]{0,3}\b"),
    re.compile(r"(?i)\b(?:pages?|pp?\.)\s?\d{1,4}(?:\s?(?:[-–,]|and|to)\s?\d{1,4})*"),
    re.compile(r"(?m)^\s*\d{1,2}[.)](?=\s)"),
]
_NUMBER = re.compile(
    r"(?<![\w.,])"
    r"(?P<neg>-)?(?P<open>\()?"
    r"(?:(?P<cur>₹|Rs\.?|INR)\s?)?"
    r"(?P<int>\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(?P<dec>\d+))?"
    r"(?P<close>\))?"
    r"(?:\s?(?P<unit>%|per\s?cent\b|percent\b|x\b|×|times\b|crores?\b|cr\b|Cr\.?|lakhs?\b|lacs?\b|L\b|days?\b))?"
)
_YEAR = re.compile(r"^(?:19|20)\d{2}$")


@dataclass(frozen=True)
class Found:
    """A number read in text: its value as written, decimals shown, its unit, and where it is."""

    value: Decimal
    decimals: int
    unit: str | None          # "%", "x", "cr", "lakh", "rupee", "days" or None
    start: int
    end: int
    raw: str
    bracketed: bool = False      # "(1.2)": a negative in accounts, or an aside; either sign may trace


def _unit(word: str | None, currency: str | None) -> str | None:
    w = (word or "").lower().replace(" ", "").rstrip(".")
    if w in ("%", "percent"):
        return "%"
    if w in ("x", "×", "times"):
        return "x"
    if w in ("cr", "crore", "crores"):
        return "cr"
    if w in ("lakh", "lakhs", "lac", "lacs", "l"):
        return "lakh"
    if w in ("day", "days"):
        return "days"
    if currency:
        return "rupee"
    return None


def blank_spans(text: str, extra: list[re.Pattern] | None = None) -> str:
    """The text with periods, dates, ordinals, ids and list counters replaced by spaces (same length)."""
    out = list(text)
    for rx in _SKIP + (extra or []):
        for m in rx.finditer(text):
            for i in range(m.start(), m.end()):
                out[i] = " "
    return "".join(out)


def find(text: str, case_id_pattern: str | None = None) -> list[Found]:
    """Every number in `text` that the check must trace, in order."""
    if not text:
        return []
    extra = [re.compile(case_id_pattern, re.I)] if case_id_pattern else []
    masked = blank_spans(text, extra)
    found = []
    for m in _NUMBER.finditer(masked):
        digits = m.group("int").replace(",", "")
        dec = m.group("dec") or ""
        unit = _unit(m.group("unit"), m.group("cur"))
        if not dec and unit is None and _YEAR.match(digits) and "," not in m.group("int"):   # "2,024" is a count
            continue
        value = Decimal(f"{digits}.{dec}" if dec else digits)
        if m.group("neg") or (m.group("open") and m.group("close")):
            value = -value
        bracketed = bool(m.group("open") and m.group("close"))
        found.append(Found(value, len(dec), unit, m.start(), m.end(), text[m.start():m.end()].strip(), bracketed))
    return found


def to_display(inr: float | int | Decimal | None, divisor: Decimal) -> Decimal | None:
    """A rupee amount in the display unit, rounded to 2 decimals."""
    if inr is None:
        return None
    return (Decimal(str(inr)) / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rupees_text(inr: float | int | Decimal | None) -> str | None:
    """A rupee amount written the Indian way, for the model to copy rather than convert: 2504979 -> "₹25,04,979"
    (0.25 crore, not 2.50); paise are kept when there are any ("₹1,250.50")."""
    if inr is None:
        return None
    value = Decimal(str(inr)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign, value = ("-" if value < 0 else ""), abs(value)
    whole, paise = int(value), value - int(value)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join(([head] if head else []) + groups + [tail])
    return f"{sign}₹{text}" + (f"{paise:.2f}"[1:] if paise else "")


def rounds_to(candidate: Decimal, shown: Decimal, decimals: int) -> bool:
    """Whether `candidate`, rounded to the decimals shown, equals `shown`; a whole number above 1 may be within 0.5%."""
    q = Decimal(1).scaleb(-decimals)
    if candidate.quantize(q, rounding=ROUND_HALF_UP) == shown:
        return True
    if decimals == 0 and abs(shown) > 1 and candidate != 0:
        return abs(candidate - shown) <= abs(candidate) * Decimal("0.005")
    return False


def periods(text: str) -> list[tuple[int, str]]:
    """The financial years and months a text names, with their positions: ("FY2026", "2026-09")."""
    return [(start, period) for start, _, period in period_spans(text)]


def period_spans(text: str) -> list[tuple[int, int, str]]:
    """The financial years and months a text names, with where each starts and ends. Each stretch of text is read
    once: "FY 2024-25" is one year, not "FY 2024-25" and again "2024-25"."""
    out: list[tuple[int, int, str]] = []
    taken: list[tuple[int, int]] = []

    def add(m: re.Match, period: str) -> None:
        if not any(a < m.end() and m.start() < b for a, b in taken):
            out.append((m.start(), m.end(), period))
            taken.append(m.span())

    for m in re.finditer(r"(?i)\bFY\s?'?(\d{2,4})(?:\s?[-–/]\s?(\d{2,4}))?", text):
        a, b = m.group(1), m.group(2)
        if b:
            year = int(b) if len(b) == 4 else int(str(a)[:2] + b) if len(a) == 4 else 2000 + int(b)
        else:
            year = int(a) if len(a) == 4 else 2000 + int(a)
        add(m, f"FY{year}")
    for m in re.finditer(r"\b((?:19|20)\d{2})\s?[-–/]\s?(\d{2})\b(?!-)", text):
        first, second = int(m.group(1)), int(m.group(2))
        if second == (first + 1) % 100:          # 2025-26 is a financial year; 2026-09 is a month
            add(m, f"FY{first + 1}")
    months = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
              "nov": 11, "dec": 12}
    for m in re.finditer(r"(?i)\b(" + _MONTH_NAMES + r")\b\.?\s?[-–']?\s?((?:19|20)?\d{2})\b", text):
        y = m.group(2)
        year = int(y) if len(y) == 4 else 2000 + int(y)
        add(m, f"{year}-{months[m.group(1).lower()[:3]]:02d}")
        # "January, February and March 2026": the months listed before it share its year
        head = m.start()
        while (prev := _LISTED_MONTH.search(text[:head])) is not None:
            add(prev, f"{year}-{months[prev.group(1).lower()[:3]]:02d}")
            head = prev.start()
    for m in re.finditer(r"\b((?:19|20)\d{2})-(0[1-9]|1[0-2])\b", text):
        add(m, f"{m.group(1)}-{m.group(2)}")
    return sorted(out)

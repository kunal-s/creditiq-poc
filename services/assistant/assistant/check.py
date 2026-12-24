"""The check (plan 5.8): every number in the answer and the explanation is traced to this turn's tool results, then
the confidence is set by code.

A number traces when, at the decimals it is shown with, it equals a value of a result (or a rupee value after a
change between rupees, lakh and crore); x and % are never swapped; a whole number above 1 may be within 0.5%; an
integer below 10 with no unit traces only against a count; and when its sentence names a year or month, the value
must belong to that period.

  high    every number traced and nothing missing
  medium  no tool result with case data backs the answer; a period or figure was missing; a second listed method or a formula that is not bank-approved was used;
          a limit was reached; a result was cut short; a number was found only in a result not listed as a source;
          or the answer repeats a number from the question that no tool gave
  low     any other number not traced, or the answer had to be replaced
A correct "cannot be given" with every number traced is high. When tools ran and none gave case data, the reply is a
"cannot be given" whatever the model's flag says (`Verdict.no_data`)."""

from __future__ import annotations

from typing import Any

import json
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import combinations, permutations

from .numbers import CRORE, LAKH, Found, find, period_spans, rounds_to

PAGE_KEYS = {"page", "first_page", "last_page", "closing_page", "left_out", "page_from", "page_to"}
# "months": how many months a year's total covers ("the first 7 months of FY2027"); without it 7 was no count.
COUNT_KEYS = {"count", "returns_count", "blocking_open", "credit_count", "debit_count", "turns", "months",
              "months_counted"}
_PERIOD_KEY = re.compile(r"^(FY\d{4})(?: \w+)?$|^(\d{4}-\d{2})$")
# What links a figure to the period after it ("0.38 cr in December 2025", "7.2% (FY2025)") or before it
# ("December 2025 at 0.38 cr", "FY2025: 7.2%").
_LINK_AFTER = re.compile(r"(?i)^\s*(?:,\s*)?(?:\(\s*|(?:in|for|during|as of|as at|at the end of|by|over)\s+"
                         r"(?:the\s+)?(?:month\s+of\s+|year\s+)?)$")
_LIST_GAP = re.compile(r"(?i)^\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)$")
# Words then a link ("revenue for "), between a figure and the period that closes its list item.
_WORDS_THEN_LINK = re.compile(r"(?i)^[^\d₹,;:]{0,40}?\b(?:in|for|during|as of|as at|by|over)\s+(?:the\s+)?$")
_DIGITS_WORD = re.compile(r"(?i)\s*digits?\b")
_LINK_BEFORE = re.compile(r"(?i)^\s*(?:[:=,–-]|at|was|were|is|of|stood at|came to|with)?\s*$")
# A clause that says a figure went down: "a decrease of 3.3%" may then match a change of -3.3.
# A comma between digits is a figure's own ("₹65,041"), not a break: cut there, "a decrease of ₹65,041 or 12.8%"
# lost its "decrease".
_CLAUSE_BREAK = re.compile(r"(?i)(?<!\d),(?!\d)|[;:()]|\b(?:while|whereas|but|and|against|compared)\b")
_FALL = re.compile(r"(?i)\b(?:decreas\w*|declin\w*|fell|fall\w*|drop\w*|lower|down|reduc\w*|dip\w*|shr[ai]nk\w*)\b")
DISPLAY = {"cr": CRORE, "lakh": LAKH, "thousand": Decimal(1000), "rupees": Decimal(1)}


@dataclass(frozen=True)
class Candidate:
    value: Decimal
    unit: str | None       # "inr", "cr", "lakh", "x", "%", "days", "count" or None
    period: str | None
    r_id: str
    change: bool = False   # a signed change ("change_pct"): "a decrease of 3.3%" may match -3.3


@dataclass
class Verdict:
    confidence: str
    notes: list[str] = field(default_factory=list)
    untraced: list[str] = field(default_factory=list)
    no_data: bool = False   # tools were called and none gave case data: the reply is a "cannot answer", whatever
                            # the model's flag says


def _unit_for(key: str, ctx_unit: str | None) -> str | None:
    if key == "inr":
        return "inr"
    if key in COUNT_KEYS or key.endswith("_count"):
        return "count"
    if key in ("pct", "share_pct", "cash_share_pct", "ready_pct", "gate_needs_pct", "change_pct", "top1_pct", "top5_pct") or key.endswith("_pct"):
        return "%"
    if key in ("value", "exact", "amount", "actual", "threshold"):
        return ctx_unit
    return None


def candidates(r_id: str, obj, unit: str | None = None, period: str | None = None, key: str = "") -> list[Candidate]:
    out: list[Candidate] = []
    if isinstance(obj, dict):
        here = obj.get("unit") if isinstance(obj.get("unit"), str) else unit
        for k, v in obj.items():
            m = _PERIOD_KEY.match(str(k))
            out += candidates(r_id, v, here, (m.group(1) or m.group(2)) if m else period, str(k))
    elif isinstance(obj, list):
        # Records ("the five largest customers") and periods ("the 12 months covered") are counted; names are not.
        if obj and (all(isinstance(v, dict) for v in obj)
                    or all(isinstance(v, str) and _PERIOD_KEY.match(v) for v in obj)):
            out.append(Candidate(Decimal(len(obj)), "count", period, r_id))
        for v in obj:
            out += candidates(r_id, v, unit, period, key)
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, (int, float)):
        if key not in PAGE_KEYS:
            out.append(Candidate(Decimal(str(obj)), _unit_for(key, unit), period, r_id, "change" in key))
    elif isinstance(obj, str) and key not in ("doc", "document", "status", "outcome", "decision", "ref"):
        for f in find(obj):
            out.append(Candidate(f.value, f.unit if f.unit != "rupee" else "inr", period, r_id))
            if f.unit is None and f.decimals == 0 and abs(f.value) < 10:
                # A small whole number in a tool's own words is a label's ("Property 1") or a count's: the answer's
                # "Property 1" reads as a bare small number, which matches only a count.
                out.append(Candidate(f.value, "count", period, r_id))
    return out


def _rupees(c: Candidate) -> Decimal | None:
    if c.unit in ("inr", None):
        return c.value
    if c.unit in DISPLAY:
        return c.value * DISPLAY[c.unit]
    return None


def matches(f: Found, c: Candidate) -> bool:
    if f.bracketed and _matches(replace(f, value=-f.value), c):
        return True
    return _matches(f, c)


def _matches(f: Found, c: Candidate) -> bool:
    small_bare = f.unit is None and f.decimals == 0 and abs(f.value) < 10
    if c.unit == "count" or small_bare:
        return c.unit == "count" and f.unit is None and c.value == f.value
    if f.unit in ("cr", "lakh", "rupee"):
        r = _rupees(c)
        if r is None:
            return False
        scale = {"cr": CRORE, "lakh": LAKH, "rupee": Decimal(1)}[f.unit]
        return rounds_to(r / scale, f.value, f.decimals)
    if f.unit in ("%", "x", "days"):
        return c.unit in (f.unit, None) and rounds_to(c.value, f.value, f.decimals)
    return rounds_to(c.value, f.value, f.decimals)


def _sentence(text: str, pos: int) -> tuple[int, int]:
    """The start and end of the sentence holding `pos`."""
    starts = [m.end() for m in re.finditer(r"[.;!?](?=\s)|\n", text[:pos])]
    start = starts[-1] if starts else 0
    stop = re.search(r"[.;!?](?=\s|$)|\n", text[pos:])
    return start, pos + stop.start() if stop else len(text)


def year_of(text: str, found: list[Found], i: int) -> tuple[str | None, set[str]]:
    """The year or month a number belongs to, and every one its sentence names. A sentence that names a period
    before its first number ("FY2025: 7.2%, FY2026: 7.1%") ties each number to the period just before it; any other
    ("7.2% in FY2025 and 7.1% in FY2026") to the period just after it; either way the search stops at the
    neighbouring numbers and never takes a period from the other side, which belongs to another number. When the
    years are listed together, after all the numbers or before them, and there are as many as numbers, they pair in
    order. None when no period is on its side: the number may then match any period the sentence names."""
    f = found[i]
    start, end = _sentence(text, f.start)
    spans = [(start + a, start + b, p) for a, b, p in period_spans(text[start:end])]
    named = [(a, p) for a, _, p in spans]
    if not named:
        return None, set()
    same = [g for g in found if start <= g.start < end]
    grouped = all(pos >= same[-1].end for pos, _ in named) or all(pos < same[0].start for pos, _ in named)
    if grouped and len(named) == len(same) > 1:      # "3.39 cr and 3.86 cr in FY2025 and FY2026": in order
        return named[same.index(f)][1], {p for _, p in named}
    prev_end = max([g.end for g in same if g.end <= f.start] or [start])
    next_start = min([g.start for g in same if g.start >= f.end] or [end])
    before = [(a, b, p) for a, b, p in spans if prev_end <= a < f.start]
    after = [(a, b, p) for a, b, p in spans if f.end <= a < next_start]
    if len(after) > 1 and _LIST_GAP.match(text[after[0][1]:after[1][0]]):
        # "X, Y and Z in January, February and March 2026 (respectively)": the months belong to all the figures
        # before them, not to the nearest one; any of the sentence's periods may match.
        return None, {p for _, p in named}
    # A period joined to the figure by a short link word wins: "at 0.38 cr in December 2025", "December 2025 at 0.38 cr".
    # When both sides link, a comma on the after side ("for FY2024 is 7.9%, for FY2025 is 9.2%") starts the next
    # item, so the period before wins.
    if before and (m := _MONTH_SPAN_START.search(text[max(start, before[-1][0] - 24):before[-1][0]])):
        # "debits for January to March 2026 as ₹38,28,463, ₹46,99,669 and ₹47,02,298": the stretch's months belong
        # to all its figures, not every one to March
        return None, {p for _, p in named} | _stretch(m, before[-1][2])
    gap_before = text[before[-1][1]:f.start] if before else ""
    linked_before = bool(before) and bool(_LINK_BEFORE.match(gap_before)) and not _closes_earlier(
        text, same, before[-1][0], comma=gap_before.strip() == ",")
    if after and _LINK_AFTER.match(text[f.end:after[0][0]]) and not (
            linked_before and text[f.end:after[0][0]].lstrip().startswith(",")):
        return after[0][2], {p for _, p in named}
    if linked_before:
        return before[-1][2], {p for _, p in named}
    before, after = [p for _, _, p in before], [p for _, _, p in after]
    period_first = named[0][0] < (same[0].start if same else end)
    # Only the sentence's own side: in "4.1 cr in FY2026 from 3.8 cr in FY2025, while ... fell to 3.06 cr from 3.14
    # cr", FY2025 belongs to 3.8, so 3.06 takes no year of its own and may match any year the sentence names.
    picks = before[-1:] if period_first else after[:1]
    return (picks[0] if picks else None), {p for _, p in named}


def _closes_earlier(text: str, same: list[Found], period_start: int, comma: bool = False) -> bool:
    """Whether the period is joined by a link word to the figure before it: in "₹3.39 cr (0.34) in FY2025, ₹3.86 cr
    in FY2026", FY2025 belongs to the first figure, so the comma after it ends a list item and is no link to the
    second figure (as it is in "FY2025: 7.2%, FY2026: 7.1%"). With only a comma between the period and the next
    figure, a few words may come between: in "₹14.48 cr profit on ₹183.23 cr revenue for FY2024, ₹19.08 cr profit
    …", FY2024 closes the item before."""
    earlier = [g for g in same if g.end <= period_start]
    gap = re.sub(r"^\s*\)", "", text[earlier[-1].end:period_start]) if earlier else ""
    return bool(earlier) and bool(_LINK_AFTER.match(gap) or (comma and _WORDS_THEN_LINK.match(gap)))


_SHORT_FORM = re.compile(r"(?i)\(\s*₹?\s*[\d.,]+\s*(?:cr|crore|lakh|lakhs)\s*\)")


def _blank(m: re.Match) -> str:
    return " " * len(m.group())


def _clause(text: str, f: Found) -> str:
    """The figure with the words around it up to a comma, "while", "and" and the like: in "credits rose 3.3% while
    debits fell", "fell" is not about 3.3%."""
    start, end = _sentence(text, f.start)
    # "(21.94 cr)" after an amount is the same amount again, not a break: "decreased by ₹21,94,44,000 (21.94 cr) or
    # 15.3%" lost its "decreased"
    left, right = _SHORT_FORM.sub(_blank, text[start:f.start]), _SHORT_FORM.sub(_blank, text[f.end:end])
    cuts = list(_CLAUSE_BREAK.finditer(left))
    stop = _CLAUSE_BREAK.search(right)
    return (left[cuts[-1].end():] if cuts else left) + f.raw + (right[:stop.start()] if stop else right)


def period_ok(c: Candidate, year: str | None, named: set[str], month: tuple[int, int | None] | None = None) -> bool:
    if c.period is None or not named:
        return True
    if (c.period == year) if year else (c.period in named):
        return True
    # "In FY2025-26: April ₹13,27,76,944, May ...": a month's figure, named by its month, in the year named. The month
    # name must stand right before the figure, so a month's figure never passes for the year's.
    if month is None or not (m := _MONTH_KEY.match(c.period)):
        return False
    y, mo = int(m[1]), int(m[2])
    if mo != month[0] or (month[1] is not None and y != month[1]):
        return False
    fy = f"FY{y + 1 if mo >= 4 else y}"
    return month[1] is not None or (fy == year if year else fy in named)


_MONTH_KEY = re.compile(r"^(\d{4})-(\d{2})$")
# Words that make figures a range over the period named: "from April 2025 to October 2026, between 12.84 cr and
# 16.67 cr", "in FY2026 the highest month was 16.67 cr". Without one, a month's figure never passes for a period's.
_RANGE = re.compile(r"(?i)\b(?:between|rang(?:e|ed|ing)|var(?:ied|ying)|lowest|highest|peak(?:ed)?|low of|high of|"
                    r"minimum|maximum)\b")


def in_span(c: Candidate, named: set[str]) -> bool:
    """A month's figure inside the stretch the sentence names: between its first and last month named, or in a
    financial year it names."""
    if c.period is None or not (m := _MONTH_KEY.match(c.period)):
        return False
    months = sorted(p for p in named if _MONTH_KEY.match(p))
    if len(months) >= 2 and months[0] <= c.period <= months[-1]:
        return True
    y, mo = int(m[1]), int(m[2])
    return f"FY{y + 1 if mo >= 4 else y}" in named
# A PAN, masked ("XXXXX2208R") or not, and a masked account or document number ("XXXXXXXX4418").
_IDENTIFIER = re.compile(r"\b(?:[Xx*]{3,}\d{3,6}[A-Za-z]?|[A-Z]{5}\d{4}[A-Z])\b")
_CANNOT_SAID = re.compile(r"(?i)\b(?:cannot|can\s*not|can't|could not)\b|\bnot (?:on file|available)\b")
_REFUSAL = re.compile(r"(?i)^\s*I\s+(?:cannot|can\s*not|can't|can\s+only|do\s+not|don't)\b")
_MONTH_SPAN_START = re.compile(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+(\d{4}))?\s*(?:to|–|-)\s*$")


def _stretch(start: re.Match, end: str) -> set[str]:
    """The months from a stretch's first ("January", "Nov 2025") to its last ("2026-03"), as "YYYY-MM"; none when the
    last is not a month or the stretch is longer than a year."""
    if not re.fullmatch(r"\d{4}-\d{2}", end):
        return set()
    y2, m2 = int(end[:4]), int(end[5:])
    m1 = _MONTH_NO[start[1].lower()]
    y1 = int(start[2]) if start[2] else (y2 if m1 <= m2 else y2 - 1)
    n = (y2 - y1) * 12 + m2 - m1
    if not 0 <= n < 12:
        return set()
    return {f"{y1 + (m1 - 1 + k) // 12}-{(m1 - 1 + k) % 12 + 1:02d}" for k in range(n + 1)}
_MONTH_BEFORE = re.compile(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+(\d{4}))?\s*[:–-]?\s*$")
_MONTH_NO = {m: n for n, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                          "dec"), start=1)}


def month_before(text: str, f: Found) -> tuple[int, int | None] | None:
    """The month (and year, if written) named right before a figure: "April ₹13,27,76,944", "Mar 2026: 4.1 cr"."""
    m = _MONTH_BEFORE.search(text[max(0, f.start - 16):f.start])
    return (_MONTH_NO[m[1].lower()], int(m[2]) if m[2] else None) if m else None


def _money(f: Found) -> Decimal | None:
    scale = {"cr": CRORE, "lakh": LAKH, "rupee": Decimal(1)}.get(f.unit or "")
    return f.value * scale if scale is not None else None


MAX_PARTS = 6        # a total of up to six shown amounts: a quarter's or a half-year's months
MAX_SHOWN = 16       # amounts tried as parts, so the search stays small


# "the applicant's balance": an answer that gives a statement as a party's.
_PARTY_SAID = re.compile(r"(?i)\b(?:co-?applicant|applicant|borrower)(?:'s|s'|’s)")


def not_party_said(res: dict, said: str, asked: str = "") -> bool:
    """A statement held by no party on this case, given as a party's (in the answer, or in the question it answers)
    without naming its holder. Told so by the tool, the model still wrote "the applicant's closing balance" off
    another person's account; held to name the party, it then left the party out and gave the figure bare."""
    holder = str(res.get("holder") or "")
    words = [w for w in re.findall(r"[a-z]+", holder.lower()) if len(w) > 1]
    named = bool(words) and all(re.search(rf"(?i)\b{re.escape(w)}\b", said) for w in words)
    party = bool(_PARTY_SAID.search(said) or _PARTY_SAID.search(asked))
    return bool(res.get("holder_note")) and party and not named


# A D-number, a year or a word of order in the question picks one document of a type ("the 2019 deed", "the latest").
_PICKS_ONE = re.compile(r"(?i)\b(?:D\d{1,3}|(?:FY|AY)\s?\d{2,4}|(?:19|20)\d{2}|latest|newest|oldest|older|newer|"
                        r"first|second|last|recent|current|previous|earlier|later)\b")


def one_of_several(res: dict, answer: str, asked: str) -> bool:
    """Several documents of one type hold the fields asked (the tool's `each`), the question picks none, and the answer
    gives only one of them, by D-number or by a figure of its own. Given both deeds and told to give each, a model
    still answered "the sale deed" from one."""
    if not res.get("each") or _PICKS_ONE.search(asked):
        return False
    held = [(res.get("document"), res.get("fields"))] + [(a.get("document"), a.get("fields"))
                                                        for a in res.get("also") or [] if a.get("fields")]
    plain = re.sub(r"[,\s]", "", answer)

    def given(d: object, fields: object) -> bool:
        if d and re.search(rf"\b{re.escape(str(d))}\b", answer):
            return True
        values = [re.sub(r"[^\d]", "", str(f.get("value") or "")) for f in (fields or {}).values() if isinstance(f, dict)]
        return any(len(v) >= 4 and v in plain for v in values)

    # one given: the others left out. None given: a figure worked from them ("₹12,25,000 apart"), held elsewhere.
    return sum(given(d, f) for d, f in held) == 1


def worked(f: Found, shown: list[Found]) -> bool:
    """A gap between two traced amounts the answer shows, or the change from one to the other in per cent, or a total
    of shown amounts in full rupees, worked out again here: the figure counts as traced only if it comes to the same.
    A total must match to the rupee, so a chance match among rounded figures cannot pass."""
    amounts = [m for t in shown if (m := _money(t)) is not None]
    if f.unit == "rupee":
        parts = sorted({t.value for t in shown if t.unit == "rupee"})[:MAX_SHOWN]
        if any(sum(c) == f.value for k in range(2, min(MAX_PARTS, len(parts)) + 1) for c in combinations(parts, k)):
            return True
    for a, b in permutations(amounts, 2):
        if f.unit in ("cr", "lakh", "rupee") and matches(f, Candidate(abs(a - b), "inr", None, "worked")):
            return True
        if f.unit == "%" and a != 0 and matches(f, Candidate(abs((b - a) / abs(a) * 100), "%", None, "worked")):
            return True
    return False


def judge(final: dict | None, results: dict[str, dict], question: str, case_pattern: str | None, *,
          limit_reached: bool, partial: bool, texts: Any, card: str | None = None,
          earlier: list[str] | None = None) -> Verdict:
    """The confidence of one answer and its notes; `texts` is the configured notes block (runtime.yaml `notes`).
    The case card holds names and counts only, so a bare whole number in it ("35 documents") traces as a count.
    `earlier` holds this chat's earlier answers that were checked and not found wanting: a follow-up may give their
    figures again without calling a tool."""
    if final is None:
        return Verdict("low")
    listed = [r for r in final.get("sources") or [] if r in results]
    by_r = {r: candidates(r, res) for r, res in results.items()}
    # abs(): "Documents (35):" reads as an account's minus 35, but a count in the card is never negative
    by_r["card"] = [Candidate(abs(c.value), "count", None, "card") for c in find(card or "", case_pattern)
                    if c.unit is None and c.decimals == 0]
    # The amount asked, written in full rupees in the card: "what limit is asked for?" needs no tool.
    by_r["card"] += [Candidate(c.value, "inr" if c.unit == "rupee" else c.unit, None, "card")
                     for c in find(card or "", case_pattern) if c.unit in ("rupee", "cr", "lakh")]
    listed.append("card")
    by_r["earlier"] = [Candidate(f.value, "inr" if f.unit == "rupee" else f.unit, None, "earlier")
                       for text in earlier or [] for f in find(text, case_pattern) if f.unit is not None]
    listed.append("earlier")
    asked = find(question, case_pattern)
    notes, untraced = [], []
    from_earlier = False                  # a figure given again from an earlier checked answer of this chat
    from_card = False                     # a figure read from the case card
    traced_to_results: list[bool] = []    # a figure found in this turn's tool results
    shown: list[Found] = []               # traced figures, in the answer or the explanation
    pending: list[Found] = []             # figures traced nowhere yet: a gap between two shown figures may still do
    for field_name in ("answer", "explanation"):
        text = final.get(field_name) or ""
        found = find(text, case_pattern)
        for i, f in enumerate(found):
            if _DIGITS_WORD.match(text, f.end):
                continue                     # "the last 4 digits 4418": how many digits, not a figure of the case
            year, named = year_of(text, found, i)
            falling = bool(_FALL.search(_clause(text, f)))
            month = month_before(text, f)
            ranged = bool(_RANGE.search(text[_sentence(text, f.start)[0]:f.start]))
            gap = text[found[i - 1].end:f.start] if i else ""
            if month is None and i and "(" in gap + f.raw[:1] and not gap.strip("( "):
                month = month_before(text, found[i - 1])     # "April ₹13,27,76,944 (13.28 cr)": the same amount

            def traced(rs: list[str], f: Found = f, year: str | None = year, named: set[str] = named,
                       falling: bool = falling, month: tuple[int, int | None] | None = month,
                       ranged: bool = ranged) -> bool:
                def one(c: Candidate) -> bool:
                    if matches(f, c):
                        return True                     # "a decrease of 3.3%" against a change of -3.3
                    return falling and c.change and c.value < 0 < f.value and matches(replace(f, value=-f.value), c)
                return any(one(c) and (period_ok(c, year, named, month) or (ranged and in_span(c, named)))
                           for r in rs for c in by_r.get(r, []))
            if traced([r for r in listed if r not in ("earlier", "card")]):
                shown.append(f)
                traced_to_results.append(True)
                continue
            if traced(["card"]):
                shown.append(f)
                from_card = True
                continue
            if traced(["earlier"]):
                shown.append(f)
                from_earlier = True
                continue
            if traced([r for r in results if r not in listed]):
                shown.append(f)
                notes.append(texts.other_source)
                traced_to_results.append(True)
            elif any(a.value == f.value and (a.unit == f.unit or a.unit is None or f.unit is None) for a in asked):
                notes.append(texts.from_question)
            else:
                pending.append(f)
    untraced += [f.raw for f in pending if not worked(f, shown)]
    # An identifier (a PAN, a masked account number) is held like a figure. Asked "and the co-applicant's?" after
    # the applicant's PAN, a model called no tool and made one up ("XXXXX1234A"); the check, which reads numbers,
    # let it pass as medium.
    pool = " ".join([json.dumps(results, ensure_ascii=False), card or "", *(earlier or [])]).upper()
    said_ids = _IDENTIFIER.findall(f"{final.get('answer') or ''} {final.get('explanation') or ''}")
    untraced += [i for i in dict.fromkeys(said_ids) if i.upper() not in pool]
    if untraced:
        return Verdict("low", [], untraced)
    # Tools gave data for this question and the answer uses none of it, only an earlier answer's figures: read both
    # valuation reports, a model gave the chat's first answer (revenue) again, word for word.
    fresh = any(traced_to_results)
    if from_earlier and not fresh and any((res.get("status") or "ok") == "ok" for res in results.values()):
        return Verdict("low", [texts.repeats_earlier], [])
    used = [results[r] for r in ([r for r in listed if r in results] or list(results))]
    if final.get("cannot_answer"):
        return Verdict("high", [], [])
    # An answer (not a "cannot be given") needs a result that carries data: "missing" or "not assessed" is no
    # ground for "no norms show a deviation".
    # Every figure traced, some to an earlier checked answer or the case card: a tool that gave nothing this turn
    # ("not open yet") does not make the answer a "cannot". Asked "which year was higher?", the figures tool said not
    # open; the answer, worked from the previous answer's two figures, was shown as "Cannot be given".
    backed = from_earlier or from_card
    # A refusal with no tool and no figure ("I cannot give a credit decision"): nothing is claimed from the case, and
    # "nothing in this case's data backs this answer" beside it only confused. A claim ("No cross-check failed.")
    # made without reading anything keeps the note.
    refusal = not results and not shown and bool(_REFUSAL.match(final.get("answer") or ""))
    # A "cannot" written as an answer, on a tool's "not on file": "cannot be given because no bank statement of the
    # applicant is on file" came out as medium with "nothing in this case's data backs this answer". It is a cannot.
    if (results and not shown and not any((res.get("status") or "ok") == "ok" for res in used)
            and _CANNOT_SAID.search(final.get("answer") or "")):
        return Verdict("high", [], [], True)
    if not refusal and not any((res.get("status") or "ok") == "ok" for res in used) and not backed:
        notes.append(texts.no_data)
    no_data = bool(results) and not backed and not any((res.get("status") or "ok") == "ok" for res in results.values())
    said = f"{final.get('answer') or ''} {final.get('explanation') or ''}"
    for res in used:
        if not_party_said(res, said, question):
            notes.append(texts.not_party_statement)
        if one_of_several(res, final.get("answer") or "", question):
            notes.append(texts.other_same_type)
        missing = _missing(res)
        if missing:
            notes.append(texts.missing.format(missing=missing))
        if _flag(res, "second_method"):
            notes.append(texts.second_method)
        if _flag(res, "approved", False):
            notes.append(texts.not_approved)
    if limit_reached:
        notes.append(texts.limit)
    if partial:
        notes.append(texts.cut_short)
    notes = list(dict.fromkeys(notes))
    return Verdict("medium" if notes else "high", notes, [], no_data)


def _missing(obj) -> str | None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("missing", "missing_months") and isinstance(v, list) and v:
                return str(v[0])
            found = _missing(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _missing(v)
            if found:
                return found
    return None


def _flag(obj, key: str, value=True) -> bool:
    if isinstance(obj, dict):
        if key in obj and obj[key] is value:
            return True
        return any(_flag(v, key, value) for v in obj.values())
    if isinstance(obj, list):
        return any(_flag(v, key, value) for v in obj)
    return False

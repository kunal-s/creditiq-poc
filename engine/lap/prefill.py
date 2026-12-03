"""Loan against property: a pasted RM message proposes values for the form (L-02.1).

The parser of business banking (engine/proposal.py) with a loan against property vocabulary
(config/lap_prefill.yaml): its normalisation, amounts, PAN and alias matching are used as they are. Every
proposed value carries where in the message it was read; a value the message does not support is left out;
two different readings are `unclear`, each with its place. Deterministic, no model call, nothing stored: the
person reviews each value and applies it (the screen marks what came from the message).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from ..contracts import FormValue, LapPrefill, LapPrefillCandidate, LapProposedValue, Span
from ..proposal import Amount, Hit, _alias_hits, _amounts, _identifier_hits, _line_bounds, normalise
from .config import load_lap_config
from .prefill_config import Vocabulary, load_vocabulary
from .prefill_people import Person, find_people, number_rows, owner_of

BT_WORDS = ("balance_transfer", "top_up")
PIN = re.compile(r"(?<![\d.,])[1-9]\d{5}(?!\d)")
PIN_LABEL = re.compile(r"(?:pin(?:[ \t]*code)?|postal[ \t]*code)[ \t]*[:\-–=]?[ \t]*$", re.I)
CITY_BEFORE_PIN = re.compile(r"([A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)[ \t]*[,\-–]?[ \t]*"
                             r"(?i:pin(?:[ \t]*code)?[ \t]*[:\-–=]?[ \t]*)?$")
CITY_LABEL = re.compile(r"\bcity[ \t]*[:\-–=][ \t]*(?P<c>[A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)")
CITY_AFTER_PREPOSITION = re.compile(r"\b(?:in|at|near)[ \t]+(?P<c>[A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)\b")
APPLICATION_ID = r"[ \t]*[:#\-–=]?[ \t]*(?P<v>(?=[A-Za-z0-9/\-]*\d)[A-Za-z0-9][A-Za-z0-9/\-]{3,24})(?![A-Za-z0-9])"
NEAR_BEFORE, NEAR_AFTER = 40, 25
TAG_GAP_BEFORE, TAG_GAP_AFTER = 35, 15
MONTHS_PER_YEAR = 12
TENOR_MONTHS = (1, 480)
MAX_ROWS = {"applicants": 6, "properties": 3}


@dataclass
class Read:
    """What the message says about one amount."""

    amount: Amount
    kind: str = "loan"
    """loan | bt | top_up | value | outstanding | income | obligation"""
    owner: Person | None = None
    note: str | None = None
    monthly: int | None = None


class _Out:
    """The proposed values, only for the fields the form has."""

    def __init__(self) -> None:
        self.values: list[LapProposedValue] = []
        self.fields = {(s.id, f.id) for s in load_lap_config().sections for f in s.fields}

    def add(self, section: str, row: int, field: str, *, value: FormValue = None, status: str = "found",
            span: Span | None = None, candidates: list[LapPrefillCandidate] | None = None,
            note: str | None = None) -> None:
        if (section, field) in self.fields and not self.has(section, row, field):
            self.values.append(LapProposedValue(section=section, row=row, field=field, value=value, status=status,
                                                span=span, candidates=candidates or [], note=note))

    def has(self, section: str, row: int, field: str) -> bool:
        return any((v.section, v.row, v.field) == (section, row, field) for v in self.values)

    def choice(self, section: str, row: int, field: str, found: list[tuple[FormValue, Hit]],
               note: str | None = None) -> None:
        """One value read once or several times alike is found; two different ones are unclear."""
        firsts: dict[str, tuple[FormValue, Hit]] = {}
        for value, hit in found:
            firsts.setdefault(repr(value), (value, hit))
        if len(firsts) == 1:
            (value, hit), = firsts.values()
            self.add(section, row, field, value=value, span=hit.span(), note=hit.note or note,
                     status="invalid" if hit.status == "invalid" else "found")
        elif firsts:
            self.add(section, row, field, status="unclear", note=note,
                     candidates=[LapPrefillCandidate(value=v, span=h.span()) for v, h in firsts.values()])


def _blank(masked: str, hits: list[Hit]) -> str:
    chars = list(masked)
    for h in hits:
        for i in range(h.start, h.end):
            chars[i] = " "
    return "".join(chars)


def _gap(masked: str, a: Amount, pattern: re.Pattern, before: int = NEAR_BEFORE, after: int = NEAR_AFTER) -> int | None:
    """How many characters lie between the amount and the nearest of the words on its line, looking
    `before` characters ahead of it and `after` behind it; None when none is there."""
    ls, le = _line_bounds(masked, a.hit.start)
    gaps = [a.hit.start - (ls + max(0, a.hit.start - before - ls) + m.end())
            for m in pattern.finditer(masked[max(ls, a.hit.start - before):a.hit.start])]
    gaps += [m.start() for m in pattern.finditer(masked[a.hit.end:min(le, a.hit.end + after)])]
    return min(gaps) if gaps else None


def _words_near(masked: str, a: Amount, pattern: re.Pattern, before: int = NEAR_BEFORE, after: int = NEAR_AFTER) -> bool:
    return _gap(masked, a, pattern, before, after) is not None


def _tag(masked: str, a: Amount, tags: list[Hit]) -> str | None:
    """BT or top-up, when the amount sits right beside the word: the nearer side wins."""
    best: tuple[int, str] | None = None
    for h in tags:
        if h.end <= a.hit.start:
            gap, limit = masked[h.end:a.hit.start], TAG_GAP_BEFORE
        elif h.start >= a.hit.end:
            gap, limit = masked[a.hit.end:h.start], TAG_GAP_AFTER
            if not re.fullmatch(r"[ \t]*(?:[-–][ \t]*)?", gap):
                continue  # "40L + top-up 45L": the word after a separator names the next amount
        else:
            continue
        if len(gap) <= limit and not re.search(r"\d|\n", gap) and (best is None or len(gap) < best[0]):
            best = (len(gap), h.value)
    return best[1] if best else None


def _earning(masked: str, a: Amount, pat: dict[str, re.Pattern]) -> str:
    """income or obligation, by the nearer of the two kinds of word; loan when neither is near."""
    income = _gap(masked, a, pat["income_words"], 25, 20)
    owed = _gap(masked, a, pat["obligation_words"], 25, 20)
    if income is None and owed is None:
        return "loan"
    return "obligation" if income is None or (owed is not None and owed <= income) else "income"


def _read_amounts(masked: str, amounts: list[Amount], voc: Vocabulary, people: list[Person],
                  case_hits: list[Hit]) -> list[Read]:
    tags = [h for h in case_hits if h.value in BT_WORDS]
    pat = {k: voc.pattern(k) for k in ("value_words", "outstanding_words", "total_words", "income_words",
                                       "obligation_words", "monthly_words", "annual_words")}
    reads = []
    for a in amounts:
        r = Read(a)
        owner = owner_of(masked, a.hit.start, people)
        tagged = _tag(masked, a, tags)
        if tagged and pat["total_words"].search(masked, a.hit.end, a.hit.end + 14):
            tagged = None
        if _words_near(masked, a, pat["value_words"], 30, 20):
            r.kind = "value"
        elif tagged:
            r.kind = "bt" if tagged == "balance_transfer" else "top_up"
        elif _words_near(masked, a, pat["outstanding_words"], 30, 25):
            r.kind = "outstanding"
        else:
            r.kind, r.owner = _earning(masked, a, pat), owner
        if r.kind in ("income", "obligation"):
            annual = _words_near(masked, a, pat["annual_words"], 25, 25)
            monthly = _words_near(masked, a, pat["monthly_words"], 25, 25)
            if annual and not monthly:
                r.monthly = round(a.values[0] / MONTHS_PER_YEAR)
                r.note = "Stated per year; divided by 12."
            elif monthly or r.kind == "obligation":
                r.monthly = a.values[0]
        reads.append(r)
    return reads


def _loan_fields(out: _Out, masked: str, reads: list[Read], case_hits: list[Hit], voc: Vocabulary) -> None:
    ids = {h.value for h in case_hits}
    bt_top_up = set(BT_WORDS) <= ids
    first = {i: next(h for h in case_hits if h.value == i) for i in ids}
    if bt_top_up:
        out.add("loan", 0, "case_type", value="bt_top_up", span=min((first[i] for i in BT_WORDS), key=lambda h: h.start).span(),
                note="The message names both a balance transfer and a top-up.")
    else:
        wanted = [h for h in case_hits if h.value in BT_WORDS] or case_hits
        out.choice("loan", 0, "case_type", [(h.value, h) for h in wanted])
    _loan_amount(out, masked, reads, voc)
    outstanding = [r for r in reads if r.kind == "outstanding"]
    if len(outstanding) == 1:
        out.add("loan", 0, "existing_outstanding_inr", value=outstanding[0].amount.values[0],
                span=outstanding[0].amount.hit.span())


def _loan_amount(out: _Out, masked: str, reads: list[Read], voc: Vocabulary) -> None:
    for kind, field in (("bt", "bt_amount_inr"), ("top_up", "topup_amount_inr")):
        part = [r for r in reads if r.kind == kind]
        if len(part) == 1:
            out.add("loan", 0, field, value=part[0].amount.values[0], span=part[0].amount.hit.span())
    plain = [r for r in reads if r.kind == "loan"]
    request = voc.pattern("request_words")
    asked = [r for r in plain if _words_near(masked, r.amount, request, 30, 20)]
    chosen = asked if len(asked) == 1 else plain
    chosen = list({tuple(r.amount.values): r for r in reversed(chosen)}.values())[::-1]  # one amount said twice
    if len(chosen) == 1 and len(chosen[0].amount.values) == 1:
        out.add("loan", 0, "loan_amount_inr", value=chosen[0].amount.values[0], span=chosen[0].amount.hit.span(),
                note=("Read as the approximate figure given." if chosen[0].amount.approximate else None))
        return
    if chosen:
        out.add("loan", 0, "loan_amount_inr", status="unclear", note="The message gives more than one amount.",
                candidates=[LapPrefillCandidate(value=v, span=r.amount.hit.span()) for r in chosen
                            for v in r.amount.values])
        return
    parts = [r for r in reads if r.kind in ("bt", "top_up")]
    if {r.kind for r in parts} == {"bt", "top_up"} and len(parts) == 2:
        out.add("loan", 0, "loan_amount_inr", value=sum(r.amount.values[0] for r in parts),
                span=Span(start=min(r.amount.hit.start for r in parts), end=max(r.amount.hit.end for r in parts)),
                note="The balance transfer and the top-up added together.")


def _tenor(out: _Out, masked: str, voc: Vocabulary) -> None:
    years = "|".join(re.escape(w) for w in sorted(voc.lists["tenor_years"], key=len, reverse=True))
    months = "|".join(re.escape(w) for w in sorted(voc.lists["tenor_months"], key=len, reverse=True))
    found: list[tuple[FormValue, Hit]] = []
    for m in re.finditer(rf"(?<![\w.,])(\d{{1,3}})(?:\.5)?[ \t-]*(?i:({years}|{months}))(?![A-Za-z])", masked):
        n = int(m[1])
        unit_is_year = re.fullmatch(rf"(?i:{years})", m[2]) is not None
        value = n * MONTHS_PER_YEAR + (MONTHS_PER_YEAR // 2 if ".5" in m[0] and unit_is_year else 0) if unit_is_year else n
        if TENOR_MONTHS[0] <= value <= TENOR_MONTHS[1]:
            found.append((value, Hit(str(value), m.start(), m.end(), kind="tenor")))
    out.choice("loan", 0, "tenor_months", found)


def _application_id(out: _Out, masked: str, voc: Vocabulary) -> None:
    labels = "|".join(re.escape(w).replace(r"\ ", r"[ \t]+") for w in sorted(voc.lists["application_id_labels"],
                                                                              key=len, reverse=True))
    found = [(m["v"].upper(), Hit(m["v"].upper(), m.start("v"), m.end("v"), kind="application"))
             for m in re.finditer(rf"(?<![A-Za-z0-9])(?i:{labels}){APPLICATION_ID}", masked)]
    out.choice("loan", 0, "application_id", found)


def _property_fields(out: _Out, masked: str, plain: str, reads: list[Read], voc: Vocabulary,
                     occupancy: list[Hit]) -> None:
    context = voc.pattern("property_context")
    out.choice("properties", 0, "property_type",
               [(h.value, h) for h in _alias_hits(plain, voc.patterns("property_types"), "property")])
    out.choice("properties", 0, "occupancy", [(h.value, h) for h in occupancy])
    values = [r for r in reads if r.kind == "value"]
    if len(values) == 1:
        out.add("properties", 0, "declared_value_inr", value=values[0].amount.values[0],
                span=values[0].amount.hit.span())
    elif values:
        out.add("properties", 0, "declared_value_inr", status="unclear", note="The message gives more than one value.",
                candidates=[LapPrefillCandidate(value=r.amount.values[0], span=r.amount.hit.span()) for r in values])
    spans = [r.amount.hit for r in reads]
    pins, cities = [], []
    for m in PIN.finditer(masked):
        if any(s.start <= m.start() < s.end for s in spans):
            continue
        before = masked[max(0, m.start() - 40):m.start()]
        ls, le = _line_bounds(masked, m.start())
        place = CITY_BEFORE_PIN.search(before)
        if PIN_LABEL.search(before) or place or context.search(masked[ls:le]):
            pins.append((m[0], Hit(m[0], m.start(), m.end(), kind="pin")))
            if place and place[1].lower() not in voc.stopwords and not context.fullmatch(place[1]):
                cities.append((place[1], Hit(place[1], m.start() - len(before) + place.start(1),
                                             m.start() - len(before) + place.end(1), kind="city")))
    out.choice("properties", 0, "pin", pins)
    cities += _cities_named(masked, context, voc)
    out.choice("properties", 0, "city", cities)


def _cities_named(masked: str, context: re.Pattern, voc: Vocabulary) -> list[tuple[FormValue, Hit]]:
    found = []
    for m in CITY_LABEL.finditer(masked):
        found.append((m["c"], Hit(m["c"], m.start("c"), m.end("c"), kind="city")))
    for m in CITY_AFTER_PREPOSITION.finditer(masked):
        ls, le = _line_bounds(masked, m.start())
        first = m["c"].split()[0].lower()
        if context.search(masked[ls:le]) and first not in voc.stopwords and first not in voc.honorifics:
            found.append((m["c"], Hit(m["c"], m.start("c"), m.end("c"), kind="city")))
    return found


def _applicant_fields(out: _Out, masked: str, plain: str, reads: list[Read], people: list[Person],
                      voc: Vocabulary) -> None:
    for p in people:
        out.add("applicants", p.row, "name", value=p.name, span=Span(start=p.start, end=p.end))
        if p.row == 0:
            continue
        out.add("applicants", p.row, "role", value=p.role or "co_applicant", span=Span(start=p.start, end=p.end),
                note=None if p.role else "Taken as a co-applicant because the message gives a relationship.")
        if p.relationship:
            out.add("applicants", p.row, "relationship", value=p.relationship, span=Span(start=p.start, end=p.end))

    def row_of(pos: int) -> int:
        owner = owner_of(masked, pos, people)
        return owner.row if owner else 0

    def read(field: str, key: str, hits: list[Hit], wrap=lambda v: v) -> None:
        rows: dict[int, list[tuple[FormValue, Hit]]] = {}
        for h in hits:
            rows.setdefault(row_of(h.start), []).append((wrap(h.value), h))
        for row, found in rows.items():
            out.choice("applicants", row, field, found)

    read("pan", "pan", _identifier_hits(masked, "pan"))
    read("profile", "profiles", _alias_hits(plain, voc.patterns("profiles"), "profile"))
    read("other_income", "other_income", _alias_hits(plain, voc.patterns("other_income"), "income"),
         lambda v: [v])
    for kind, field in (("income", "monthly_income_inr"), ("obligation", "monthly_obligations_inr")):
        found = [r for r in reads if r.kind == kind and r.monthly]
        rows: dict[int, list[Read]] = {}
        for r in found:
            rows.setdefault(r.owner.row if r.owner else 0, []).append(r)
        for row, rs in rows.items():
            if len(rs) == 1:
                out.add("applicants", row, field, value=rs[0].monthly, span=rs[0].amount.hit.span(), note=rs[0].note)
            else:
                out.add("applicants", row, field, status="unclear", note="The message gives more than one amount.",
                        candidates=[LapPrefillCandidate(value=r.monthly, span=r.amount.hit.span()) for r in rs])


def propose(text: str) -> LapPrefill:
    norm = normalise(text)
    masked = norm.masked
    voc = load_vocabulary()
    out = _Out()
    people = number_rows(find_people(masked, voc), MAX_ROWS["applicants"])
    case_hits = _alias_hits(masked, voc.patterns("case_types"), "case_type")
    claimed = (_alias_hits(masked, voc.patterns("end_uses"), "end_use") + _alias_hits(masked, voc.patterns("roles"), "role")
               + _alias_hits(masked, voc.patterns("relationships"), "relationship"))
    occupancy = _alias_hits(masked, voc.patterns("occupancies"), "occupancy")
    plain = _blank(masked, claimed + occupancy)
    reads = _read_amounts(masked, _amounts(masked), voc, people, case_hits)
    _loan_fields(out, masked, reads, case_hits, voc)
    _tenor(out, masked, voc)
    out.choice("loan", 0, "end_use", [(h.value, h) for h in _alias_hits(masked, voc.patterns("end_uses"), "end_use")])
    _application_id(out, masked, voc)
    _applicant_fields(out, masked, plain, reads, people, voc)
    _property_fields(out, masked, plain, reads, voc, occupancy)
    order = {"loan": 0, "applicants": 1, "properties": 2}
    values = sorted(out.values, key=lambda v: (order[v.section], v.row))
    return LapPrefill(text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), values=values,
                      stripped=norm.stripped)

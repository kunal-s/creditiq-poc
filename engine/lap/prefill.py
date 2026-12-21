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
from ..names import normalise_name, similarity
from .prefill_people import ADDRESS_NUMBER, Person, find_people, named_on_line, number_rows, owner_of

BT_WORDS = ("balance_transfer", "top_up")
# Six digits on their own: not the tail of an identifier ("LAPAPP/2026/118204") or of a longer number; "Pune-411038"
# still reads.
PIN = re.compile(r"(?<![\w.,/])[1-9]\d{5}(?![\w/])")
PIN_LABEL = re.compile(r"(?:pin(?:[ \t]*code)?|postal[ \t]*code)[ \t]*[:\-–=]?[ \t]*$", re.I)
CITY_BEFORE_PIN = re.compile(r"([A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)[ \t]*[,\-–]?[ \t]*"
                             r"(?i:pin(?:[ \t]*code)?[ \t]*[:\-–=]?[ \t]*)?$")
CITY_BEFORE_STATE = re.compile(r"([A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)[ \t]*,[ \t]*$")
CITY_LABEL = re.compile(r"\bcity[ \t]*[:\-–=][ \t]*(?P<c>[A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)")
CITY_AFTER_PREPOSITION = re.compile(r"\b(?:in|at|near)[ \t]+(?P<c>[A-Z][a-z]+(?:[ \t][A-Z][a-z]+)?)\b")
APPLICATION_ID = r"[ \t]*[:#\-–=]?[ \t]*(?P<v>(?=[A-Za-z0-9/\-]*\d)[A-Za-z0-9][A-Za-z0-9/\-]{3,24})(?![A-Za-z0-9])"
NEAR_BEFORE, NEAR_AFTER = 40, 25
TAG_GAP_BEFORE, TAG_GAP_AFTER = 35, 15
MONTHS_PER_YEAR = 12
TENOR_MONTHS = (1, 480)
SAME_OWNER = 0.85
ATTACHMENT_LINE = re.compile(r"^[ \t]*(?:[-*•]|\d+[.)])?[ \t]*[^\s:]+\.(?:pdf|docx?|xlsx?|csv|jpe?g|png|tiff?|zip|txt)[ \t]*$",
                             re.I | re.M)
ATTACHMENT_HEADING = re.compile(r"^[ \t]*(?:documents?|attachments?|enclosures?|files?)\b[^\n:]{0,30}:[ \t]*$", re.I | re.M)
ORGANISATION_START = re.compile(r"[A-Z][\w&'.-]*(?:[ \t]+(?:[A-Z][\w&'.-]*|&|of(?=[ \t]+[A-Z])))*")
OWNER_SPLIT = re.compile(r"[ \t]*(?:,|&|\band\b)[ \t]*")
AADHAAR = re.compile(
    r"(?<![A-Za-z0-9])(?i:aadhaar|aadhar|uid)(?:[ \t]*(?i:no\b\.?|number|card))?[ \t]*[:\-–=]?[ \t]*"
    r"(?:(?:[xX*•]{4}[ \t-]*){1,2}|(?i:ending(?:[ \t]+(?:in|with))?|last[ \t]*(?:4|four)(?:[ \t]*digits)?)[ \t]*[:\-–=]?[ \t]*)"
    r"(?P<d>\d{4})(?![\d])")
NO_INSTALMENTS = re.compile(r"(?<![A-Za-z])(?i:no|nil|zero)[ \t]+(?:(?i:existing|current)[ \t]+)?(?i:emis?|loans?|obligations?)(?![A-Za-z])")
# A labelled line that starts a property ("Property: ...", "Property 2: ...", "- Collateral: ..."), and a line that
# starts something else ("Requirement: ...", "Property owner (joins as co-owner): ..."): short words, then a colon.
LINE_START = r"^[ \t]*(?:[-*•][ \t]*|\d+[.)][ \t]*)?"
LABEL_NUMBER = r"(?:[ \t]*(?:no\.?[ \t]*)?\d{1,2})?"
OTHER_LABEL = re.compile(LINE_START + r"[A-Za-z][A-Za-z ()/&'-]{0,40}:", re.M)
BLANK_LINE = re.compile(r"^[ \t]*$", re.M)
SELF_WORDS = re.compile(r"(?:the[ \t]+)?(?:applicant|borrower|self|main[ \t]+applicant)", re.I)
CO_WORDS = re.compile(r"(?:the[ \t]+)?co[ -]?(?:applicant|borrower)", re.I)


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


def _without_attachments(masked: str) -> str:
    """The list of attached files is not read: a file name ("Medical_Registration.pdf", "Plot14.pdf") says what
    was sent, not what the loan is. Same length, so every place read is still the place in the message."""
    out = masked
    for pattern in (ATTACHMENT_LINE, ATTACHMENT_HEADING):
        out = pattern.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), out)
    return out


def _blank(masked: str, hits: list[Hit]) -> str:
    chars = list(masked)
    for h in hits:
        for i in range(h.start, h.end):
            chars[i] = " "
    return "".join(chars)


def _gap(masked: str, a: Amount, pattern: re.Pattern, before: int = NEAR_BEFORE, after: int = NEAR_AFTER,
         bracket_breaks: bool = False) -> int | None:
    """How many characters lie between the amount and the nearest of the words on its line, looking
    `before` characters ahead of it and `after` behind it; None when none is there. With `bracket_breaks`, a word
    before the amount and closed off from it by a bracket ("(EMI Rs 2,63,810), Rs 2,04,00,000") is not near."""
    ls, le = _line_bounds(masked, a.hit.start)
    window = max(ls, a.hit.start - before)
    gaps = [a.hit.start - (window + m.end())
            for m in pattern.finditer(masked[window:a.hit.start])
            if not (bracket_breaks and ")" in masked[window + m.end():a.hit.start])]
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
    income = _gap(masked, a, pat["income_words"], 25, 20, bracket_breaks=True)
    owed = _gap(masked, a, pat["obligation_words"], 25, 20, bracket_breaks=True)
    if income is None and owed is None:
        return "loan"
    return "obligation" if income is None or (owed is not None and owed <= income) else "income"


def _of_the_loan_taken_over(masked: str, a: Amount, pat: dict[str, re.Pattern], people: list[Person]) -> bool:
    """The instalment of the loan a balance transfer closes ("(loan a/c 123, outstanding Rs 35 lakh, EMI Rs 40,199)")
    is no obligation of an applicant: the amount is inside brackets that also give the outstanding balance, or on a
    line that names no one and gives the outstanding balance."""
    ls, le = _line_bounds(masked, a.hit.start)
    opens = masked.rfind("(", ls, a.hit.start)
    if opens >= 0 and masked.find(")", opens, a.hit.start) < 0:
        close = masked.find(")", a.hit.end, le)
        if pat["outstanding_words"].search(masked, opens, close if close >= 0 else le):
            return True
    return not named_on_line(masked, a.hit.start, people) and bool(pat["outstanding_words"].search(masked, ls, le))


def _is_outstanding(masked: str, a: Amount, pat: dict[str, re.Pattern]) -> bool:
    """The balance of the loan taken over: an outstanding word is near, and nearer than a word for an instalment
    ("outstanding Rs 35 lakh, EMI Rs 40,199": the instalment is not the balance)."""
    balance = _gap(masked, a, pat["outstanding_words"], 30, 25)
    owed = _gap(masked, a, pat["obligation_words"], 25, 20)
    return balance is not None and (owed is None or balance < owed)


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
        total = pat["total_words"].search(masked, a.hit.end, a.hit.end + 14)
        if tagged and total and not re.search(r"[;,.()\n]", masked[a.hit.end:total.start()]):
            tagged = None  # "BT + top-up 85L total": the amount is the total; after a break ("; total Rs 55L") it is not
        if _words_near(masked, a, pat["value_words"], 30, 20):
            r.kind = "value"
        elif tagged:
            r.kind = "bt" if tagged == "balance_transfer" else "top_up"
        elif _is_outstanding(masked, a, pat):
            r.kind = "outstanding"
        else:
            r.kind, r.owner = _earning(masked, a, pat), owner
        if r.kind == "obligation" and _of_the_loan_taken_over(masked, a, pat, people):
            r.kind = "existing_emi"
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
    _existing_lender(out, masked, case_hits, voc)
    _transfer_amount(out, reads, outstanding, bt_top_up)


def _existing_lender(out: _Out, masked: str, case_hits: list[Hit], voc: Vocabulary) -> None:
    """The lender whose loan is taken over: named after a word such as "existing lender", or after "from" / "with"
    on a line that names the balance transfer or the top-up."""
    labels = "|".join(re.escape(w).replace(r"\ ", r"[ \t]+") for w in sorted(voc.lists["lender_words"], key=len, reverse=True))
    found: list[tuple[FormValue, Hit]] = []
    patterns = [rf"(?<![A-Za-z])(?i:{labels})[ \t]*(?:[:\-–=]|(?i:is|with|from))?[ \t]*"]
    lines = {_line_bounds(masked, h.start) for h in case_hits if h.value in BT_WORDS}
    patterns += [r"(?<![A-Za-z])(?i:from|with)[ \t]+"] if lines else []
    for i, pattern in enumerate(patterns):
        for m in re.finditer(pattern, masked):
            if i and not any(ls <= m.start() < le for ls, le in lines):
                continue
            name = ORGANISATION_START.match(masked, m.end())
            words = name[0].split() if name else []
            if not words or words[0].lower().rstrip(".") in voc.honorifics or words[0].lower() in voc.stopwords:
                continue
            kept: list[str] = []
            for w in words:
                if w.lower().rstrip(".,") in voc.stopwords and kept:
                    break
                kept.append(w)
            text = " ".join(kept).rstrip(",;")
            found.append((text, Hit(text, m.end(), m.end() + len(text), kind="lender")))
    out.choice("loan", 0, "existing_lender", found)


def _transfer_amount(out: _Out, reads: list[Read], outstanding: list[Read], bt_top_up: bool) -> None:
    """With a top-up named, the balance transfer is the outstanding balance of the loan taken over, when the message
    gives that and no amount of its own."""
    if bt_top_up and len(outstanding) == 1 and not any(r.kind == "bt" for r in reads):
        out.add("loan", 0, "bt_amount_inr", value=outstanding[0].amount.values[0], span=outstanding[0].amount.hit.span(),
                note="Taken as the outstanding balance of the loan transferred.")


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
        return
    if len(parts) == 1:  # a balance transfer or a top-up alone: its amount is the loan asked for
        out.add("loan", 0, "loan_amount_inr", value=parts[0].amount.values[0], span=parts[0].amount.hit.span())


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


def _property_blocks(masked: str, voc: Vocabulary) -> list[tuple[int, int]]:
    """Where each property offered on its own labelled line is described (L-04.2: each property is its own record):
    from its label ("Property: residential flat, ...", "Property 2: plot, ...") to the next such line, a blank line,
    a line that starts with a label not about the property ("Requirement: ...", where "Owners: ..." goes on), or the
    end. Fewer than two such lines: none, and the whole message is read for one property."""
    labels = "|".join(re.escape(w).replace(r"\ ", r"[ \t]+") for w in sorted(voc.lists["property_labels"], key=len, reverse=True))
    starts = [m.start() for m in re.finditer(rf"{LINE_START}(?i:{labels}){LABEL_NUMBER}[ \t]*[:\-–=]", masked, re.M)]
    if len(starts) < 2:
        return []
    detail = voc.pattern("property_detail_labels")
    blocks = []
    for i, start in enumerate(starts):
        limit = starts[i + 1] if i + 1 < len(starts) else len(masked)
        line_end = _line_bounds(masked, start)[1]
        stops = [m.start() for m in BLANK_LINE.finditer(masked, line_end + 1, limit)]
        stops += [m.start() for m in OTHER_LABEL.finditer(masked, line_end + 1, limit) if not detail.search(m[0])]
        blocks.append((start, min(stops, default=limit)))
    return blocks


def _within(text: str, start: int, end: int) -> str:
    """The text with everything outside [start, end) blanked: same length, so every place read is still the place in
    the message."""
    return re.sub(r"[^\n]", " ", text[:start]) + text[start:end] + re.sub(r"[^\n]", " ", text[end:])


def _properties(out: _Out, masked: str, plain: str, reads: list[Read], voc: Vocabulary, occupancy: list[Hit],
                people: list[Person]) -> None:
    """One property, read from the whole message; or, when two or more labelled lines each describe one, a row per
    line read from that line alone (a line that names nothing of a property takes no row), up to the form's limit."""
    blocks = _property_blocks(masked, voc)
    if not blocks:
        _property_fields(out, 0, masked, plain, reads, voc, occupancy)
        _owners(out, 0, masked, people, voc)
        return
    row, limit = 0, _max_rows("properties")
    for start, end in blocks:
        if row >= limit:
            break
        before = len(out.values)
        inside = _within(masked, start, end)
        _property_fields(out, row, inside, _within(plain, start, end),
                         [r for r in reads if start <= r.amount.hit.start < end], voc,
                         [h for h in occupancy if start <= h.start < end])
        _owners(out, row, inside, people, voc)
        if len(out.values) > before:
            row += 1


def _max_rows(section: str) -> int:
    return next(s.max_rows for s in load_lap_config().sections if s.id == section)


def _property_fields(out: _Out, row: int, masked: str, plain: str, reads: list[Read], voc: Vocabulary,
                     occupancy: list[Hit]) -> None:
    context = voc.pattern("property_context")
    _property_type(out, row, plain, voc)
    generic = voc.pattern("occupancy_generic")
    specific = [h for h in occupancy if not generic.fullmatch(masked[h.start:h.end])]
    out.choice("properties", row, "occupancy", [(h.value, h) for h in specific or occupancy])
    values = [r for r in reads if r.kind == "value"]
    if len(values) == 1:
        out.add("properties", row, "declared_value_inr", value=values[0].amount.values[0],
                span=values[0].amount.hit.span())
    elif values:
        out.add("properties", row, "declared_value_inr", status="unclear", note="The message gives more than one value.",
                candidates=[LapPrefillCandidate(value=r.amount.values[0], span=r.amount.hit.span()) for r in values])
    spans = [r.amount.hit for r in reads]
    pins, cities = [], []
    states = {w.lower() for w in voc.lists["states"]}
    for m in PIN.finditer(masked):
        if any(s.start <= m.start() < s.end for s in spans):
            continue
        before = masked[max(0, m.start() - 40):m.start()]
        ls, le = _line_bounds(masked, m.start())
        place = CITY_BEFORE_PIN.search(before)
        if PIN_LABEL.search(before) or place or context.search(masked[ls:le]):
            pins.append((m[0], Hit(m[0], m.start(), m.end(), kind="pin")))
            if place and place[1].lower() in states:  # "Sahyadripur, Maharashtra 411947": the place before the state
                place = CITY_BEFORE_STATE.search(before[:place.start()])
            elif place and (place[1].lower() in voc.stopwords or context.fullmatch(place[1])):
                place = None
            if place:
                cities.append((place[1], Hit(place[1], m.start() - len(before) + place.start(1),
                                             m.start() - len(before) + place.end(1), kind="city")))
    out.choice("properties", row, "pin", pins)
    cities += _cities_named(masked, context, voc)
    out.choice("properties", row, "city", cities)


def _property_type(out: _Out, row: int, plain: str, voc: Vocabulary) -> None:
    """The kind of property: the first words after a property label ("Property: residential flat, ...") when they
    name one; else every kind named anywhere, the numbers of an address ("Plot No. 14") not counting."""
    patterns = voc.patterns("property_types")
    labels = "|".join(re.escape(w).replace(r"\ ", r"[ \t]+") for w in sorted(voc.lists["property_labels"], key=len, reverse=True))
    hits = _alias_hits(plain, patterns, "property")
    for m in re.finditer(rf"(?<![A-Za-z])(?i:{labels}){LABEL_NUMBER}[ \t]*[:\-–=][ \t]*(?P<s>[^,;\n]*)", plain):
        named = [h for h in hits if m.start("s") <= h.start and h.end <= m.end("s")]
        if len({h.value for h in named}) == 1:
            out.choice("properties", row, "property_type", [(h.value, h) for h in named])
            return
    if len({h.value for h in hits}) > 1:
        bare = ADDRESS_NUMBER.sub(lambda m: " " * len(m[0]), plain)
        hits = _alias_hits(bare, patterns, "property") or hits
    out.choice("properties", row, "property_type", [(h.value, h) for h in hits])


def _owners(out: _Out, row: int, masked: str, people: list[Person], voc: Vocabulary) -> None:
    """Who owns the property, after a word such as "owned by": an applicant's name (or "the applicant") gives that
    applicant's row key (a1, a2, ... in the order of the form); any other name is an owner who is not an applicant."""
    words = "|".join(re.escape(w).replace(r"\ ", r"[ \t]+") for w in sorted(voc.lists["owner_words"], key=len, reverse=True))
    keys: list[str] = []
    others: list[str] = []
    first = last = None
    for m in re.finditer(rf"(?<![A-Za-z])(?i:{words})(?![A-Za-z])[ \t]*[:\-–=]?[ \t]*", masked):
        ls, le = _line_bounds(masked, m.end())
        end = min(le, *(x for x in (masked.find(c, m.end()) for c in (";", ". ")) if x >= 0), le)
        for piece in OWNER_SPLIT.split(masked[m.end():end]):
            name = _owner_name(piece, voc)
            if not name:
                continue
            owner = _owner_row(name, people)
            if owner is not None:
                keys.append(f"a{owner + 1}")
            elif _is_organisation(name, voc):
                continue
            elif name.split()[0][:1].isupper() and len(name.split()) > 1:
                others.append(name)
            else:
                continue
            at = masked.index(piece.strip(), m.end()) if piece.strip() else m.end()
            first = at if first is None else first
            last = at + len(piece.strip())
    if first is not None and last is not None:
        span = Span(start=first, end=last)
        if keys:
            out.add("properties", row, "owners", value=list(dict.fromkeys(keys)), span=span)
        if others:
            out.add("properties", row, "other_owners", value=list(dict.fromkeys(others)), span=span)


def _owner_name(piece: str, voc: Vocabulary) -> str:
    words = piece.strip().rstrip(".").split()
    while words and words[0].lower().rstrip(".") in voc.honorifics:
        words = words[1:]
    return " ".join(words)


def _is_organisation(name: str, voc: Vocabulary) -> bool:
    """An organisation or a place that is not an applicant (the existing lender, a society) is no owner."""
    return bool({w.lower().strip(".,") for w in name.split()} & set(voc.lists["non_person_words"]))


def _owner_row(name: str, people: list[Person]) -> int | None:
    if SELF_WORDS.fullmatch(name):
        return 0
    if CO_WORDS.fullmatch(name):
        return next((p.row for p in people if p.role == "co_applicant"), None)
    scored = [(similarity(normalise_name(p.name), normalise_name(name)), p.row) for p in people]
    best = max(scored, default=(0.0, None))
    return best[1] if best[0] >= SAME_OWNER else None


def _cities_named(masked: str, context: re.Pattern, voc: Vocabulary) -> list[tuple[FormValue, Hit]]:
    found = []
    for m in CITY_LABEL.finditer(masked):
        found.append((m["c"], Hit(m["c"], m.start("c"), m.end("c"), kind="city")))
    for m in CITY_AFTER_PREPOSITION.finditer(masked):
        ls, le = _line_bounds(masked, m.start())
        first = m["c"].split()[0].lower()
        following = re.match(r"[ \t]*([A-Za-z]+)", masked[m.end("c"):])
        if following and following[1].lower() in voc.lists["non_person_words"]:
            continue  # "at Vidyaranya Educational Society": an organisation, not a place
        if context.search(masked[ls:le]) and first not in voc.stopwords and first not in voc.honorifics:
            found.append((m["c"], Hit(m["c"], m.start("c"), m.end("c"), kind="city")))
    return found


def _applicant_fields(out: _Out, masked: str, plain: str, reads: list[Read], people: list[Person],
                      voc: Vocabulary) -> None:
    for p in people:
        out.add("applicants", p.row, "name", value=p.name, span=Span(start=p.start, end=p.end))
        if p.row == 0:
            if p.main and not p.role:
                out.add("applicants", 0, "role", value="applicant", span=Span(start=p.start, end=p.end))
            continue
        out.add("applicants", p.row, "role", value=p.role or "co_applicant", span=Span(start=p.start, end=p.end),
                note=None if p.role else "Taken as a co-applicant because the message gives a relationship.")
        if p.relationship:
            out.add("applicants", p.row, "relationship", value=p.relationship, span=Span(start=p.start, end=p.end))

    def row_of(pos: int) -> int:
        owner = owner_of(masked, pos, people)
        return owner.row if owner else 0

    context = voc.pattern("property_context")

    def read(field: str, key: str, hits: list[Hit], wrap=lambda v: v) -> None:
        rows: dict[int, list[tuple[FormValue, Hit]]] = {}
        for h in hits:
            ls, le = _line_bounds(masked, h.start)
            if not named_on_line(masked, h.start, people) and context.search(masked[ls:le]):
                continue  # a line about the property, naming no one, says nothing about a person
            rows.setdefault(row_of(h.start), []).append((wrap(h.value), h))
        for row, found in rows.items():
            out.choice("applicants", row, field, found)

    read("pan", "pan", _identifier_hits(masked, "pan"))
    read("gstin", "gstin", _identifier_hits(masked, "gstin"))
    read("udyam", "udyam", _identifier_hits(masked, "udyam"))
    read("profile", "profiles", _alias_hits(plain, voc.patterns("profiles"), "profile"))
    read("other_income", "other_income", _alias_hits(plain, voc.patterns("other_income"), "income"),
         lambda v: [v])
    read("form60", "form60", [Hit("true", m.start(), m.end(), kind="form60")
                              for m in voc.pattern("form60_words").finditer(masked)], lambda v: True)
    read("aadhaar_last4", "aadhaar", [Hit(m["d"], m.start("d"), m.end("d"), kind="aadhaar")
                                      for m in AADHAAR.finditer(masked)])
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
    for m in NO_INSTALMENTS.finditer(masked):  # "no existing EMIs": nothing is paid each month
        out.add("applicants", row_of(m.start()), "monthly_obligations_inr", value=0, span=Span(start=m.start(), end=m.end()))


def propose(text: str) -> LapPrefill:
    norm = normalise(text)
    masked = _without_attachments(norm.masked)
    voc = load_vocabulary()
    out = _Out()
    people = number_rows(find_people(masked, voc), _max_rows("applicants"))
    case_hits = _alias_hits(masked, voc.patterns("case_types"), "case_type")
    claimed = (_alias_hits(masked, voc.patterns("end_uses"), "end_use") + _alias_hits(masked, voc.patterns("roles"), "role")
               + _alias_hits(masked, voc.patterns("relationships"), "relationship"))
    occupancy = _alias_hits(masked, voc.patterns("occupancies"), "occupancy")
    ignored = [Hit(m[0], m.start(), m.end()) for m in voc.pattern("ignored_phrases").finditer(masked)]
    plain = _blank(masked, claimed + occupancy + ignored)
    reads = _read_amounts(masked, _amounts(masked), voc, people, case_hits)
    _loan_fields(out, masked, reads, case_hits, voc)
    _tenor(out, masked, voc)
    out.choice("loan", 0, "end_use", [(h.value, h) for h in _alias_hits(masked, voc.patterns("end_uses"), "end_use")])
    _application_id(out, masked, voc)
    _applicant_fields(out, masked, plain, reads, people, voc)
    _properties(out, masked, plain, reads, voc, occupancy, people)
    order = {"loan": 0, "applicants": 1, "properties": 2}
    values = sorted(out.values, key=lambda v: (order[v.section], v.row))
    return LapPrefill(text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), values=values,
                      stripped=norm.stripped)

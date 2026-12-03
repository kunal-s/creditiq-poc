"""The people a pasted RM message names, for the applicants of the LAP form (L-02.1, L-03).

A person is a name read after an honorific, after a word that names the part they play (applicant,
co-applicant, guarantor, wife, husband, ...) or before one in brackets or after a comma. The first person
not named as someone else's relation is the main applicant; the others follow in the order of the message.
Whatever else the message says about a person is read on the line that names them (engine/lap/prefill.py)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..names import normalise_name, similarity
from ..proposal import _NAME_WORD, _PERSON, Hit, _is_stop, _line_bounds
from .prefill_config import Vocabulary

SAME_PERSON = 0.9
MAIN_WORDS = r"applicant|borrower|customer|client"
JOINERS = r"(?:is|are|:|-|–|=|name)?"


@dataclass
class Person:
    name: str
    start: int
    end: int
    role: str | None = None
    relationship: str | None = None
    main: bool = False
    row: int = 0
    hits: dict[str, Hit] = field(default_factory=dict)
    """Where each value read for this person came from, by form field."""

    def distance(self, pos: int) -> int:
        return 0 if self.start <= pos <= self.end else (pos - self.end if pos > self.end else self.start - pos)


def _alternatives(voc: Vocabulary) -> tuple[str, dict[str, tuple[str, str]]]:
    """One alternation of every word that names a part (role or relationship), longest first, and what
    each word means: (kind, option id)."""
    meaning: dict[str, tuple[str, str]] = {}
    for kind in ("roles", "relationships"):
        for oid, words in voc.options[kind].items():
            for w in words:
                meaning[w.lower()] = (kind, oid)
    alts = "|".join(re.escape(w).replace(r"\ ", r"[ \t]+") for w in sorted(meaning, key=len, reverse=True))
    return alts, meaning


def _clean(raw: str, voc: Vocabulary) -> str | None:
    """The name up to its first connecting word, without a leading honorific; None when nothing of it is
    a name."""
    words = raw.split()
    while words and words[0].lower().rstrip(".") in voc.honorifics:
        words = words[1:]
    kept: list[str] = []
    for w in words:
        if _is_stop(w, voc):  # type: ignore[arg-type]  # only .stopwords is read
            break
        kept.append(w)
    return " ".join(kept) or None


def find_people(masked: str, voc: Vocabulary) -> list[Person]:
    """Every person named, in the order of the message, each at most once."""
    alts, meaning = _alternatives(voc)
    hon = "|".join(re.escape(h) for h in sorted(voc.honorifics, key=len, reverse=True))
    person = rf"(?:(?i:{hon})\.?[ \t]+)?(?P<n>{_PERSON})"
    found: list[Person] = []

    def add(m: re.Match, tag: str | None) -> None:
        name = _clean(m["n"], voc)
        if name is None:
            return
        start = m.start("n") + m["n"].index(name.split()[0])
        p = Person(name=name, start=start, end=start + len(name))
        kind, oid = meaning.get(re.sub(r"\s+", " ", tag or "").lower(), (None, None))
        if kind == "roles":
            p.role = oid
        elif kind == "relationships":
            p.relationship = oid
        elif tag and tag.lower() in MAIN_WORDS.split("|"):
            p.main = True
        found.append(p)

    before = rf"(?<![A-Za-z])(?P<t>(?i:{alts}|{MAIN_WORDS}))[ \t]*(?i:{JOINERS})[ \t]*{person}"
    for m in re.finditer(before, masked):
        add(m, m["t"])
    for m in re.finditer(rf"(?<![A-Za-z])(?i:{hon})\.?[ \t]+(?P<n>{_PERSON})", masked):
        add(m, None)
    # Two or more capitalised words after "for" ("loan for Meera Joshi") or before a bracket ("Meera Joshi (business)").
    full = rf"(?P<n>{_NAME_WORD}(?:[ \t]+{_NAME_WORD}){{1,3}})"
    for m in re.finditer(rf"(?<![A-Za-z])(?i:for|name)[ \t]*(?i:is|:|-|–|=)?[ \t]*{full}", masked):
        add(m, None)
    for m in re.finditer(rf"{full}[ \t]*\(", masked):
        add(m, None)
    after = rf"(?P<n>{_NAME_WORD}(?:[ \t]+{_NAME_WORD}){{0,3}})[ \t]*[(,\-–][ \t]*(?P<t>(?i:{alts}))(?![A-Za-z])"
    for m in re.finditer(after, masked):
        add(m, m["t"])
    return _merge(found)


def _merge(found: list[Person]) -> list[Person]:
    """One person per name: what is known of them from every mention is kept, the first mention places them."""
    people: list[Person] = []
    for p in sorted(found, key=lambda p: p.start):
        same = next((q for q in people if q.start <= p.start < q.end or
                     similarity(normalise_name(q.name), normalise_name(p.name)) >= SAME_PERSON), None)
        if same is None:
            people.append(p)
            continue
        same.role = same.role or p.role
        same.relationship = same.relationship or p.relationship
        same.main = same.main or p.main
    return people


def number_rows(people: list[Person], max_rows: int) -> list[Person]:
    """Row 0 is the main applicant: the one named so, else the first named as no one's relation. The others
    follow in order; those past the form's limit are left out."""
    related = [p for p in people if p.role or p.relationship]
    main = next((p for p in people if p.main), None) or next((p for p in people if p not in related), None)
    ordered = ([main] if main else []) + [p for p in people if p is not main]
    offset = 0 if main else 1
    for i, p in enumerate(ordered):
        p.row = i + offset
    return [p for p in ordered if p.row < max_rows]


# The end of a sentence: a full stop, question or exclamation mark or semicolon before a space, but not
# the full stop of an honorific or of "Rs." ("Mr. Rohan", "Rs. 60 lakh"); a decimal point has no space after it.
_SENTENCE_END = re.compile(
    r"(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSmt)(?<!\bShri)(?<!\bRs)(?<!\bNo)[.!?;](?=\s)")


def _sentence_bounds(masked: str, pos: int, ls: int, le: int) -> tuple[int, int]:
    start, end = ls, le
    for m in _SENTENCE_END.finditer(masked, ls, le):
        if m.end() <= pos:
            start = m.end()
        else:
            end = m.end()
            break
    return start, end


def owner_of(masked: str, pos: int, people: list[Person]) -> Person | None:
    """The person a value at `pos` belongs to: in its sentence, the person last named before it, else the
    nearest named after it; then the same on its line ("Mr Rohan Mehta, salaried, monthly salary 2.5 lakh.
    Wife Priya Mehta as co-applicant." gives the salary to Rohan Mehta, though Priya Mehta is named nearer);
    failing that the only person named; failing that the main applicant, when there is one."""
    ls, le = _line_bounds(masked, pos)
    ss, se = _sentence_bounds(masked, pos, ls, le)
    for lo, hi in ((ss, se), (ls, le)):
        scope = [p for p in people if lo <= p.start < hi]
        before = [p for p in scope if p.start <= pos]
        if before:
            return max(before, key=lambda p: p.start)
        if scope:
            return min(scope, key=lambda p: (p.distance(pos), p.start))
    if len(people) == 1:
        return people[0]
    return next((p for p in people if p.row == 0), None)

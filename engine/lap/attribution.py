"""Loan against property: whose a document is, one reading for the checklist, the required fields and the
cross-checks (docs/lap-functional-requirements.md L-07.5).

- An applicant's documents are those the checklist attributes to them (engine/lap/checklist.py): by PAN, then the
  last four digits of the Aadhaar number, then name (a rent agreement's landlord, then its tenant), then the
  applicant's business; a document naming no one counts for the only applicant with an item that takes it.
- A property's documents are told apart by the owners' names they show (each name of a list such as "A and
  D. B. Waghmare", an initial for a first name allowed), then by the PIN code of their address, then by a flat,
  plot, survey or CTS number a document already told apart shows for one property only, then by the city; when
  more than one property is still left, by the property whose owners are every name shown. A document whose
  names are no owner's is told apart by its address alone. With one property, every property document is that
  property's.

A document that cannot be told apart counts for no one: it waits for a person, as its party flag asks.
Read-only, pure.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from ..completeness import Doc
from ..configstore import reader
from ..contracts import CaseDetail, LapApplicant, LapCaseDetail, LapProperty
from ..names import same_by_parts, similarity
from ..parties import name_tolerance
from .checklist import applicant_of, claimants, derive, other_owners, owners_for
from .config import load_lap_config
from .labels import text

LIST_ITEM = re.compile(r"^(.+)\[\d+\]$")
"""A list field's element as the pipeline stores it ("buyer_names[0]"); a table's cell has a column after it."""
NAME_SPLIT = re.compile(r"\s*(?:,|;|&|\band\b)\s*", re.IGNORECASE)
"""Where one value lists several names ("A, B and C")."""
UNIT = re.compile(r"\b(flat|shop|plot|house|survey|cts|gat|khasra)\s*(?:no\.?|number|#)?\s*[:\-]?\s*([A-Za-z0-9/\-]*\d[A-Za-z0-9/\-]*)",
                  re.IGNORECASE)
UNIT_LABELS = {"gat": "survey", "khasra": "survey"}
"""A gat or khasra number is a survey number."""
Pairs = Iterable[tuple[str, str]]
"""(document type, field) pairs."""


def given(value: object) -> bool:
    return value is not None and value is not False and str(value).strip() not in ("", "[]")


def values(d: Doc, field: str) -> list[object]:
    """What the document shows for a field: its value, or each element of a list field."""
    value = d.fields.get(field)
    found: list[object] = list(value[0]) if value is not None and isinstance(value[0], list) else (
        [value[0]] if value is not None else [])
    found += [v for k, (v, _) in d.fields.items() if (m := LIST_ITEM.match(k)) and m[1] == field]
    return [v for v in found if given(v)]


def applicant_documents(root: Path, case: CaseDetail, detail: LapCaseDetail, docs: list[Doc]) -> dict[str, list[Doc]]:
    """Each applicant's documents, as the checklist attributes them."""
    lap = reader.load_checklist_taxonomy(root).lap
    claimed = claimants(derive(lap, load_lap_config(), case.case_type, detail), docs) if lap else {}
    owners = owners_for(docs, detail.applicants, name_tolerance(root))
    out: dict[str, list[Doc]] = {}
    for d in docs:
        key = applicant_of(d, owners, claimed)
        if key is not None:
            out.setdefault(key, []).append(d)
    return out


def owner_names(p: LapProperty, applicants: list[LapApplicant]) -> list[str]:
    """The property's owners as the form gives them: its applicant owners and the owners who are not applicants."""
    keys = p.values.get("owners")
    named = {a.key: a.name for a in applicants}
    return [named[k] for k in (keys if isinstance(keys, list) else []) if k in named] + other_owners(p)


def _in(word: str, where: str) -> bool:
    return bool(word) and re.search(rf"(?<!\w){re.escape(word)}(?!\w)", where, re.IGNORECASE) is not None


def _shown(d: Doc, pairs: Pairs) -> list[object]:
    return [v for t, f in pairs if t in d.types for v in values(d, f)]


def split_names(value: str) -> list[str]:
    """The names one value lists ("A and D. B. Waghmare" -> "A", "D. B. Waghmare")."""
    return [n.strip() for n in NAME_SPLIT.split(value) if n.strip()]


def units(value: str) -> dict[str, str]:
    """The flat, shop, plot, house, survey (gat, khasra) and CTS numbers an address prints, the first of each kind,
    by kind ("Gat No. 88/1B" -> survey 881B)."""
    found: dict[str, str] = {}
    for label, number in UNIT.findall(value):
        label = label.lower()
        found.setdefault(UNIT_LABELS.get(label, label), re.sub(r"[^A-Z0-9]", "", number.upper()))
    return found


def _same_person(a: str, b: str, tolerance: float) -> bool:
    return similarity(a, b) >= tolerance or same_by_parts(a, b)


def _narrow(found: list[LapProperty], keep) -> list[LapProperty]:
    """The properties `keep` allows, when it allows some; all of them otherwise."""
    narrowed = [p for p in found if keep(p)]
    return narrowed or found


def property_of(d: Doc, properties: list[LapProperty], owners: dict[str, list[str]], by_names: Pairs,
                by_place: Pairs, tolerance: float, known_units: dict[str, set[tuple[str, str]]] | None = None) -> str | None:
    """The key of the property a document is about: the properties one of whose owners it names (all of them when
    it names no owner), narrowed by the PIN code its address shows, then by a unit number only one property's other
    documents show (`known_units`), then by the city, then to the property whose owners are every name it shows;
    None when it cannot be told apart."""
    names = [n for v in _shown(d, by_names) for n in split_names(str(v))]
    found = _narrow(properties, lambda p: any(_same_person(n, o, tolerance) for n in names for o in owners[p.key]))
    where = " ".join(str(v) for v in _shown(d, by_place))
    shown = set(units(where).items())
    for keep in (lambda p: _in(text(p.values.get("pin")), where),
                 lambda p: bool(shown & (known_units or {}).get(p.key, set())),
                 lambda p: _in(text(p.values.get("city")), where),
                 lambda p: bool(names) and all(any(_same_person(n, o, tolerance) for o in owners[p.key]) for n in names)):
        if len(found) == 1:
            break
        found = _narrow(found, keep)
    return found[0].key if len(found) == 1 else None


def _units_of_each(found: dict[str, list[Doc]], by_place: Pairs) -> dict[str, set[tuple[str, str]]]:
    """For each property, the unit numbers its documents show that no other property's documents show."""
    seen = {key: {u for d in docs for v in _shown(d, by_place) for u in units(str(v)).items()}
            for key, docs in found.items()}
    return {key: mine - {u for other, theirs in seen.items() if other != key for u in theirs}
            for key, mine in seen.items()}


def property_documents(root: Path, detail: LapCaseDetail, docs: list[Doc], types: set[str], by_names: Pairs,
                       by_place: Pairs) -> dict[str, list[Doc]]:
    """Each property's documents of these types: every one with a single property, otherwise those told apart. A
    document not told apart at first is read again with the unit numbers the documents told apart show."""
    theirs = [d for d in docs if types & set(d.types)]
    properties = list(detail.properties)
    if len(properties) == 1:
        return {properties[0].key: theirs}
    owners = {p.key: owner_names(p, detail.applicants) for p in properties}
    tolerance = name_tolerance(root)
    by_names, by_place = list(by_names), list(by_place)
    first = {d.id: property_of(d, properties, owners, by_names, by_place, tolerance) for d in theirs}
    told: dict[str, list[Doc]] = {}
    for d in theirs:
        if first[d.id] is not None:
            told.setdefault(first[d.id], []).append(d)
    known = _units_of_each(told, by_place)
    out: dict[str, list[Doc]] = {}
    for d in theirs:
        key = first[d.id] or property_of(d, properties, owners, by_names, by_place, tolerance, known)
        if key is not None:
            out.setdefault(key, []).append(d)
    return out

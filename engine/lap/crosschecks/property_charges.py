"""Charges on a property (L-24.1 XL-16, L-22.3): the charges the encumbrance certificate, the CERSAI search and the
title search report list, each held against the loans the case knows of.

- the tables are read as printed entries: a line that wraps inside a cell continues the entry above it;
- a charge subsists unless its entry reads as released (config/app.yaml `lap_crosschecks` `released_words`), or, in
  an encumbrance certificate, a release entry names the same lender (as its holder or its executant); a charge entry
  is one whose nature reads as a charge (`charge_words`), so a sale or a gift is not one; a charge the title search
  report states in words is released when the registers show that lender's charges all released;
- a subsisting charge is explained when its holder is the lender of a loan the application declares, a live loan of
  the bureau, the loan the case takes over (released when it is taken over) or the existing loan a top-up is on;
  a holder is that lender when the names agree or the lender's own word is in it;
- a subsisting charge nothing explains fails, and blocks (L-22.3);
- the check cannot pass while a document on file is not read for its charges, or one the checklist expects is not
  on file."""

from __future__ import annotations

import re

from dataclasses import dataclass, field

from ... import facts as facts_module
from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context, _finding, _side
from .obligations import _same, bt_lender, bureau_loans, is_lender
from .view import LapView, absent, amount, configured_words, declared_side, join, mentions, text, view

EC, CERSAI, TITLE = "encumbrance_certificate", "cersai_search_report", "title_search_report"
ORDER = [EC, CERSAI, TITLE]
UNNAMED = "an unnamed holder"
MIN_WORD = 4
"""A lender is found in a free text by its first significant word, which is at least this long."""
inr = facts_module.inr


@dataclass
class Charge:
    doc: object
    lender: str
    kind: str
    amount: float | None
    subsisting: bool
    explained_by: str = ""
    cells: list = field(default_factory=list)
    beside: str = ""
    """With no holder read: the words of the entry's next column, where the reader may have put the holder's."""


def _cell(row: dict, name: str) -> str:
    return text(row[name].value) if row.get(name) else ""


DATE_LIKE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4})\b")


def _starts_ec(row: dict) -> bool:
    """An encumbrance certificate entry opens with its date or its registered document number."""
    return bool(DATE_LIKE.search(_cell(row, "date")) or re.search(r"\d", _cell(row, "document")))


def _starts_cersai(row: dict) -> bool:
    """A CERSAI entry opens with its asset or security interest id, or its date."""
    return bool(re.search(r"\d", _cell(row, "asset_id") + _cell(row, "security_interest_id"))
                or DATE_LIKE.search(_cell(row, "date")))


def _entries(rows: list[dict], starts) -> list[tuple[dict[str, str], list]]:
    """A table's entries as printed. The reader makes a line that wraps inside a cell a row of its own ("Mortgage
    (deed of" / "mortgage and loan" / "agreement)"; "Larkspur Capital" / "Finance Limited"), so a row that does not
    open an entry continues the one above it, its cells joined on. Each entry keeps its rows' stored values, the
    first row's first, for its evidence."""
    out: list[tuple[dict[str, str], list]] = []
    for r in rows:
        cells = {k: _cell(r, k) for k in r}
        if out and not starts(r):
            joined, values = out[-1]
            for k, val in cells.items():
                if val:
                    joined[k] = f"{joined.get(k, '')} {val}".strip()
            values.extend(r.values())
        else:
            out.append((cells, list(r.values())))
    return out


def _key_word(name: str) -> str:
    """The word a lender is known by: its first word of at least MIN_WORD letters that is not a generic word of
    lenders' names (config/app.yaml `lap_crosschecks` `lender_generic_words`: bank, finance, housing, limited ...)."""
    generic = {w.lower() for w in configured_words("lender_generic_words")}
    return next((w for w in re.findall(r"[a-z]+", name.lower()) if len(w) >= MIN_WORD and w not in generic), "")


def _holds(ctx: Context, holder: str, lender: str, *, one_way: bool = False) -> bool:
    """Whether a charge's holder, as read, is this lender: the same name, or the lender's own word in the holder
    (a holder read with a neighbouring cell's words, "Waghmare Alderwood Finserv", or only partly, is still
    Alderwood). `one_way` looks only for the lender's word in the holder, for a holder that is a sentence."""
    if not holder or not lender:
        return False
    if not one_way and _same(ctx, holder, lender):
        return True
    word = _key_word(lender)
    if word and re.search(rf"(?<![a-z]){word}(?![a-z])", holder.lower()):
        return True
    back = "" if one_way else _key_word(holder)
    return bool(back) and re.search(rf"(?<![a-z]){back}(?![a-z])", lender.lower()) is not None


def _ec_charges(ctx: Context, d) -> list[Charge]:
    entries = _entries(d.rows("encumbrances"), _starts_ec)
    released = configured_words("released_words")
    # A release deed is executed by the lender in favour of the owner: either name may be the lender's.
    releases = [[e.get("holder", ""), e.get("executant", "")] for e, _ in entries if mentions(released, e.get("nature", ""))]
    out = []
    for e, values in entries:
        nature = e.get("nature", "")
        if mentions(released, nature) or not mentions(configured_words("charge_words"), nature):
            continue
        holder = e.get("holder", "")
        said = " ".join((e.get("remarks", ""), e.get("document", ""), e.get("status", "")))
        gone = mentions(released, said) or any(
            not any(names) or any(_holds(ctx, n, holder) for n in names if n) for names in releases if holder or any(names))
        out.append(Charge(d, holder or UNNAMED, nature, amount(e.get("amount", "")), not gone, cells=values,
                          beside="" if holder else e.get("executant", "")))
    return out


def _cersai_charges(d) -> list[Charge]:
    out = []
    for e, values in _entries(d.rows("charges"), _starts_cersai):
        lender, status = e.get("lender", ""), e.get("status", "")
        if not (lender or status or e.get("amount")):
            continue
        out.append(Charge(d, lender or UNNAMED, e.get("type") or "Charge", amount(e.get("amount", "")),
                          not mentions(configured_words("released_words"), status), cells=values))
    return out


def _says_no_charge(said: str) -> bool:
    """Whether the report's statement says the property has no charge. It opens with a no-charge word ("Nil. No
    mortgage, charge or lien is registered", "Free from all encumbrances"), or names a no-charge word and no charge;
    and it makes no exception ("Nil, save a mortgage in favour of ..."), which keeps it a charge."""
    head = said.strip().lstrip("-–—:;,. ").lower()
    none = configured_words("no_charge_words")
    opens = any(re.match(rf"{re.escape(w.lower())}(?![a-z0-9])", head) for w in none)
    says_none = opens or (mentions(none, said) and not mentions(configured_words("charge_words"), said))
    return says_none and not mentions(configured_words("charge_exception_words"), said)


def _title_charges(d) -> list[Charge]:
    stored = d.get("encumbrances_found")
    said = text(stored.value) if stored is not None else ""
    if not said or _says_no_charge(said):
        return []
    return [Charge(d, said, "Charge", None, not mentions(configured_words("released_words"), said), cells=[stored])]


def charges_of(ctx: Context, d) -> list[Charge]:
    if EC in d.types:
        return _ec_charges(ctx, d)
    if CERSAI in d.types:
        return _cersai_charges(d)
    return _title_charges(d)


def is_read(d) -> bool:
    """Whether the document is read for its charges: a table of them, or what says there are none."""
    if EC in d.types:
        return bool(d.rows("encumbrances") or d.get("issue_date", "period_to", "certificate_number", "property_description"))
    if CERSAI in d.types:
        if d.rows("charges"):
            return True
        found = d.get("charges_found")
        return amount(found.value) == 0 if found is not None else bool(d.get("search_date", "searched_for"))
    return d.get("encumbrances_found") is not None


def _known_loans(ctx: Context, v: LapView) -> list[tuple[str, str]]:
    """(lender, where the case knows the loan from)."""
    known = [(lender, "the loan to be taken over") for lender in [bt_lender(v)] if lender]
    existing = text(v.loan.get("existing_lender"))
    if existing and not known:
        # A top-up: the existing loan stays, and its charge with it.
        known.append((existing, "the existing loan the top-up is on"))
    for d in v.everyones("application_form"):
        for r in d.rows("existing_loans_declared"):
            lender = _cell(r, "lender")
            if is_lender(lender):
                known.append((lender, "a loan declared on the application"))
    for a in v.applicants:
        known += [(loan.lender, "a live loan on the bureau report") for loan in bureau_loans(v, a.key).live]
    return known


def _explain(ctx: Context, charge: Charge, known: list[tuple[str, str]]) -> str:
    title = TITLE in charge.doc.types
    found = next((origin for lender, origin in known if _holds(ctx, charge.lender, lender, one_way=title)), "")
    if found or not charge.beside:
        return found
    # No holder read: a known lender's own word in the next column ("Meera Joshi and Silverleaf Housing") is the
    # holder the reader put there; the charge is named after that lender.
    for lender, origin in known:
        if _holds(ctx, charge.beside, lender, one_way=True):
            charge.lender = lender
            return origin
    return ""


def _released_elsewhere(ctx: Context, found: dict, docs: list) -> None:
    """A charge the title search report states in words is released when the encumbrance certificate or the
    CERSAI search shows that lender's charge released and none of its charges subsisting: the registers record the
    release, and the report's sentence is often cut short ("... in favour of Peninsula Union Bank dated")."""
    registry = [c for d in docs if TITLE not in d.types for c in found[id(d)]]
    for d in docs:
        if TITLE not in d.types:
            continue
        for c in found[id(d)]:
            same = [r for r in registry if r.lender != UNNAMED and _holds(ctx, c.lender, r.lender, one_way=True)]
            if c.subsisting and same and not any(r.subsisting for r in same):
                c.subsisting = False


def _summary(c: Charge) -> str:
    return " · ".join(p for p in (c.kind if TITLE not in c.doc.types else "", c.lender,
                                   inr(c.amount) if c.amount else "",
                                   "subsisting" if c.subsisting else "released") if p)


def _items(v: LapView, bad: list[Charge]) -> str:
    out = []
    for c in bad:
        where = v.ctx.type_names.get(c.doc.types[0], "document").lower()
        what = f"a subsisting {c.kind.lower()} in favour of {c.lender}" if TITLE not in c.doc.types else \
            f"the title search report states {c.lender}"
        out.append(f"{what}{f' ({inr(c.amount)})' if c.amount else ''} in the {where}")
    return "; ".join(out)


def charges(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    known = _known_loans(ctx, v)
    declared = declared_side(join(f"{lender} ({origin})" for lender, origin in known) or "None", "Loans known to the case")
    for p in v.properties:
        scope = v.property_scope(p)
        docs = sorted(v.of(p.key, *ORDER), key=lambda d: ORDER.index(next(t for t in ORDER if t in d.types)))
        gap = absent(v, rule, scope, p.key, types=ORDER, na=f"No charge document of {scope} has been read yet.")
        if not docs:
            out.append(gap)
            continue
        found = {id(d): charges_of(ctx, d) for d in docs}
        _released_elsewhere(ctx, found, docs)
        for c in (c for cs in found.values() for c in cs):
            c.explained_by = _explain(ctx, c, known) if c.subsisting else ""
        unexplained = [c for cs in found.values() for c in cs if c.subsisting and not c.explained_by]
        unread = [d for d in docs if not is_read(d)]
        sides = [declared]
        for d in docs:
            cs = found[id(d)]
            shown = "; ".join(_summary(c) for c in cs) if cs else ("No charge listed" if is_read(d) else "Not read yet")
            sides.append(_side(v.label(d), shown, d.evidence(*(c.cells[0] for c in cs[:1] if c.cells)), False,
                               awaiting=any(s.pending for s in d.fields.values()),
                               differs=any(c in unexplained for c in cs), sources=d.types[:1]))
        if unexplained:
            out.append(_finding(ctx, rule, "fail", sides, scope, property=scope, items=_items(v, unexplained)))
        elif unread:
            names = join(v.ctx.type_names.get(d.types[0], d.types[0]).lower() for d in unread)
            out.append(_finding(ctx, rule, "incomplete", sides, scope,
                                note=f"The {names} of {scope} is not read for its charges yet."))
        elif gap.outcome == "incomplete":
            out.append(_finding(ctx, rule, "incomplete", sides, scope, note=gap.explanation, missing=gap.missing))
        else:
            explained = [c for cs in found.values() for c in cs if c.subsisting]
            note = (f"Every subsisting charge on {scope} is explained: "
                    f"{join(f'{c.lender} as {c.explained_by}' for c in explained)}."
                    if explained else f"No subsisting charge is listed on {scope}.")
            out.append(_finding(ctx, rule, "pass", sides, scope, note=note))
    return out

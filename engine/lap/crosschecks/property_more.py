"""Property checks that look beyond one property's own documents (L-24.1 XL-17 and XL-18).

- XL-17: a property valued more than once: the market values stay within a configured variance of each other;
- XL-18: the same property on another loan against property case in the store, found on a strong key and nothing
  weaker (the property tax number, the deed's registration number, or the same PIN code with the same flat, shop,
  plot or house number).

XL-18 reads other cases, so it is held to two rules.

- It names another appraisal by its id only when everyone who may open this case may open that one too: a case is
  opened by its creator and by the roles that read every case (engine/api.py `_case_for`), so that is when both were
  created by the same user. Otherwise it says "another appraisal". The finding is stored once and shown to
  everyone who opens the case, so what it names is decided when it is made.
- Its result depends on the store, so the finding records how many other appraisals it compared against (and
  which, where it may name them), the way a rule that depends on a configuration records its version."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from ... import facts as facts_module
from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context, _finding, _rows, _side, _variance
from ...db import connect
from .property import PIN, TITLE, _units
from .view import PROPERTY_TYPES, LapView, absent, amount, join, text, view

ANOTHER = "another appraisal"
NOT_ALNUM = re.compile(r"[^A-Z0-9]")
MIN_KEY = 3
"""A tax or registration number shorter than this is not a key."""
inr = facts_module.inr


# --- XL-17: valuation variance ---


def valuation_variance(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 10.0)
    for p in v.properties:
        scope = v.property_scope(p)
        reports = v.of(p.key, "valuation_report")
        if not reports:
            out.append(absent(v, rule, scope, p.key, types=["valuation_report"],
                              na=f"No valuation report of {scope} has been read yet."))
            continue
        if len(reports) == 1:
            out.append(_finding(ctx, rule, "not_applicable", [], scope,
                                note=f"{scope} has one valuation report; there is nothing to hold it against."))
            continue
        valued = [(d, s, amount(s.value)) for d in reports if (s := d.get("market_value")) is not None]
        valued = sorted([x for x in valued if x[2]], key=lambda x: -x[2])
        if len(valued) < 2:
            out.append(_finding(ctx, rule, "incomplete", [], scope,
                                note=f"The valuation reports of {scope} are not read for their market value yet."))
            continue
        high, low = valued[0][2], valued[-1][2]
        variance = _variance(high, low)
        failed = variance > allowed
        sides = [_side(v.label(d), value, d.evidence(s), s.manual, awaiting=s.pending,
                       differs=failed and value in (high, low), field_ids=[s.field_id], sources=d.types[:1])
                 for d, s, value in valued[:6]]
        detail = _rows(["Market value", "Difference from the highest"],
                       [(v.label(d), [value, f"{_variance(high, value):.1f}%"], failed and value == low)
                        for d, _, value in valued])
        if failed:
            out.append(_finding(ctx, rule, "fail", sides, scope, detail=detail, property=scope, left=inr(high),
                                right=inr(low), variance=f"{variance:.1f}%", count=str(len(valued))))
        else:
            out.append(_finding(ctx, rule, "pass", sides, scope, detail=detail,
                                note=f"The {len(valued)} valuations of {scope} are {variance:.1f}% apart, "
                                     f"within {allowed:g}%."))
    return out


# --- XL-18: the same property on another case ---


@dataclass(frozen=True)
class Key:
    """One way a document identifies a property: its kind, the normalised value matched on and the value as shown."""

    kind: str
    norm: str
    shown: str
    doc: object = None
    stored: object = None

    @property
    def same(self) -> tuple[str, str]:
        return self.kind, self.norm


KIND_LABELS = {"tax": "property tax number", "registration": "deed registration number", "address": "PIN code and unit"}


def _compact(value: object) -> str:
    return NOT_ALNUM.sub("", text(value).upper())


def keys_of(docs: list, form_pins: list[str]) -> list[Key]:
    """The strong keys of a set of property documents. `form_pins`: the PIN codes the case's form gives the
    property, used for an address that prints a unit number and no PIN code."""
    found: list[Key] = []
    for d in docs:
        for field, kind, types in (("property_id", "tax", ("property_tax_receipt",)),
                                   ("registration_number", "registration", (TITLE,))):
            stored = d.get(field)
            if stored is not None and set(d.types) & set(types) and len(_compact(stored.value)) >= MIN_KEY:
                found.append(Key(kind, _compact(stored.value), text(stored.value), d, stored))
        for field in ("property_description", "property_address"):
            stored = d.get(field)
            if stored is None or not set(d.types) & PROPERTY_TYPES:
                continue
            units = _units(text(stored.value))
            pins = list(dict.fromkeys(PIN.findall(text(stored.value)))) or (form_pins if len(form_pins) == 1 else [])
            for pin in pins:
                for label, number in units.items():
                    found.append(Key("address", f"{pin}/{label}/{number}", f"PIN {pin}, {label} {number}", d, stored))
    return found


def _other_cases(conn: sqlite3.Connection, ctx: Context) -> list[tuple[str, str | None, list[Key]]]:
    """Each other loan against property case in the store, in id order, with its property keys."""
    out = []
    for row in conn.execute("""SELECT c.id, c.created_by FROM cases c JOIN lap_cases l ON l.case_id = c.id
                               WHERE c.id <> ? ORDER BY c.id""", (ctx.case.id,)):
        docs = [d for d in facts_module.load_documents(conn, ctx.root, row["id"]) if set(d.types) & PROPERTY_TYPES]
        pins = [text(p.get("pin")) for p in _form_properties(conn, row["id"]) if text(p.get("pin"))]
        out.append((row["id"], row["created_by"], keys_of(docs, pins)))
    return out


def _form_properties(conn: sqlite3.Connection, case_id: str) -> list[dict]:
    import json

    return [json.loads(r["values"]) for r in
            conn.execute('SELECT "values" FROM lap_properties WHERE case_id = ? ORDER BY seq', (case_id,))]


def may_name(ctx: Context, created_by: str | None) -> bool:
    """Whether everyone who may open this case may open the other: the same creator (the roles that read every
    case read both)."""
    return bool(created_by) and created_by == ctx.case.created_by


def same_property(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    conn = connect(ctx.root)
    try:
        others = _other_cases(conn, ctx)
    finally:
        conn.close()
    compared = _compared_row(ctx, others)
    for p in v.properties:
        scope = v.property_scope(p)
        pin = text(p.values.get("pin"))
        mine = keys_of(v.of(p.key), [pin] if pin else [])
        if not mine:
            out.append(absent(v, rule, scope, p.key, types=["property_tax_receipt", TITLE],
                              na=f"No document of {scope} has a property tax number, a registration number or an "
                                 "address with a unit number to look for it by.",
                              unread=f"The documents of {scope} are not read for a property tax number, a "
                                     "registration number or an address with a unit number yet."))
            continue
        out.append(_property_finding(ctx, rule, scope, mine, others, compared))
    return out


def _compared_row(ctx: Context, others: list) -> tuple[str, list, bool]:
    named = [cid for cid, by, _ in others if may_name(ctx, by)]
    hidden = len(others) - len(named)
    shown = join(named) + (f"{' and ' if named else ''}{hidden} more" if hidden else "")
    return "Other appraisals compared", [str(len(others)), shown or "none"], False


def _property_finding(ctx: Context, rule: CrossCheckRule, scope: str, mine: list[Key], others: list,
                      compared: tuple[str, list, bool]) -> Finding:
    matches = []
    for case_id, created_by, theirs in others:
        by_kind = {k.same: k for k in theirs}
        hits = [(m, by_kind[m.same]) for m in mine if m.same in by_kind]
        if hits:
            matches.append((case_id if may_name(ctx, created_by) else ANOTHER, hits))
    own = [_side(f"This appraisal: {KIND_LABELS[k.kind]}", k.shown, k.doc.evidence(k.stored), k.stored.manual,
                 awaiting=k.stored.pending, field_ids=[k.stored.field_id], sources=k.doc.types[:1])
           for k in _first_of_each_kind(mine)]
    if not matches:
        detail = _rows(["Appraisals", "Named"], [compared])
        return _finding(ctx, rule, "pass", own, scope, detail=detail,
                        note=f"{scope} is on no other appraisal ({len(others)} compared).")
    sides = own + [_side(label, "; ".join(f"{KIND_LABELS[m.kind]} {m.shown}" for m, _ in hits), [], differs=True)
                   for label, hits in matches[:5]]
    detail = _rows(["Matched on", "Value"], [compared] + [
        (label, [join(KIND_LABELS[m.kind] for m, _ in hits), join(m.shown for m, _ in hits)], True)
        for label, hits in matches])
    items = "; ".join(f"{label} (same {join(KIND_LABELS[m.kind] for m, _ in hits)})" for label, hits in matches)
    return _finding(ctx, rule, "fail", sides, scope, detail=detail, property=scope, items=items,
                    count=str(len(matches)))


def _first_of_each_kind(keys: list[Key]) -> list[Key]:
    seen, out = set(), []
    for k in keys:
        if k.kind not in seen:
            seen.add(k.kind)
            out.append(k)
    return out

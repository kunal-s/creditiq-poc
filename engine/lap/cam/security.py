"""The memo's security sections (L-29 sections 8 and 9): each property offered with its owners, the documents on
file and the legal opinion; then its valuations, the value used and the loan to value. CreditIQ states no value or
title opinion of its own: every value and opinion is a vendor report's, cited, or a person's (LAP principle 4)."""

from __future__ import annotations

from ...cam import NONE, _facts, _join, _note, _paragraph, _subheading, _t, _table
from ...contracts import CamBlock, CamText, LapProperty
from .. import labels, norm_property as np_
from ..checklist import other_owners
from ..norm_inputs import rupees
from ..verification_config import term_text
from .draft import LapDraft, actual, evidence_of, judged, read_of
from .money import norm_working

AMOUNTS = {"market_value", "distress_value", "consideration", "amount_paid"}
# What the memo reads off each kind of property document, in order: the first two given.
PROPERTY_READS = {
    "property_title": ("instrument", "registration_number", "registration_date", "buyer_names"),
    "property_tax_receipt": ("property_id", "assessee_name", "tax_period"),
    "approved_plan": ("permission_number", "issuing_authority", "permission_date"),
    "title_search_report": ("opinion", "advocate", "period_searched"),
    "encumbrance_certificate": ("certificate_number", "period_from", "period_to"),
    "valuation_report": ("valuer", "market_value"),
}


def _owners(d: LapDraft, p: LapProperty) -> str:
    keys = p.values.get("owners")
    names = {a.key: a.name for a in d.applicants}
    listed = [names.get(k, k) for k in keys] if isinstance(keys, list) else []
    return _join(listed + other_owners(p)) or NONE


def _reads(doc) -> CamText:
    found = []
    for name in PROPERTY_READS.get(next(iter(doc.types), ""), ()):
        value = read_of([doc], name)
        figure = np_.amount(doc.get(name).value) if value is not None and name in AMOUNTS else None
        value = _t(rupees(figure), value.citations) if figure else value
        if value is not None:
            found.append(value)
        if len(found) == 2:
            break
    if not found:
        return _t(NONE, doc.evidence()[:1])
    return _t(" · ".join(f.text for f in found), [e for f in found for e in f.citations])


def _documents(d: LapDraft, p: LapProperty) -> list[CamBlock]:
    docs = d.env.v.by_property.get(p.key, [])
    if not docs:
        return [_note("No document of this property is on file.")]
    rows = [[_t(d.env.v.label(doc), doc.evidence()[:1]), _reads(doc)] for doc in docs]
    return [_table(["Document", "Reads"], rows, title="Documents on file")]


def _legal_task(d: LapDraft, p: LapProperty) -> CamText | None:
    v = d.verifications
    if v is None:
        return None
    kinds = {k.id: k for k in v.kinds}
    statuses = {s.id: s.label for s in v.statuses}
    outcomes = {o.id: o.label for o in v.outcomes}
    tasks = [t for t in v.tasks if t.scope == p.key and t.needed and "legal" in t.kind]
    if not tasks:
        return None
    words = "; ".join(f"{term_text(kinds[t.kind].label) if t.kind in kinds else t.kind}: "
                      f"{term_text(outcomes.get(t.outcome or '', statuses.get(t.status, t.status)))}" for t in tasks)
    return _t(words)


def _one_property(d: LapDraft, p: LapProperty) -> list[CamBlock]:
    declared = p.values.get("declared_value_inr")
    rows = [("Type", _t(d.option("property_types", labels.text(p.values.get("property_type")) or None) or NONE)),
            ("Occupancy", _t(d.option("occupancies", labels.text(p.values.get("occupancy")) or None) or NONE)),
            ("Where", _t(labels.place(p.values) or NONE)),
            ("Owners", _t(_owners(d, p))),
            ("Value declared", _t(rupees(declared) + " (declared)" if isinstance(declared, int) else NONE)),
            ("Title opinion", _t(f"{actual(d.part('title_opinion', p.key)).text} · "
                                 f"{judged(d.part('title_opinion', p.key)).text}",
                                 actual(d.part("title_opinion", p.key)).citations))]
    legal = _legal_task(d, p)
    if legal is not None:
        rows.append(("Legal verification", legal))
    return [_subheading(d.property_label(p)), _facts(rows), *_documents(d, p)]


def property_(d: LapDraft) -> list[CamBlock]:
    if not d.properties:
        return [_note("No property is on the case.")]
    blocks: list[CamBlock] = []
    for p in d.properties:
        blocks += _one_property(d, p)
    return blocks


# --- 9. Valuation and LTV ---

VALUATION_COLUMNS = (("valuer", "Valuer"), ("report_date", "Report date"), ("market_value", "Market value"),
                     ("distress_value", "Distress value"), ("residual_life_years", "Residual life (years)"))


def _valuations(d: LapDraft, p: LapProperty) -> list[CamBlock]:
    reports = d.env.v.of(p.key, "valuation_report")
    if not reports:
        return [_note("No valuation report of this property is on file.")]
    rows = []
    for doc in reports:
        cells = []
        for name, _ in VALUATION_COLUMNS:
            found = read_of([doc], name)
            if found is not None and name in ("market_value", "distress_value"):
                amount = np_.amount(doc.get(name).value)
                found = _t(rupees(amount), found.citations) if amount else found
            cells.append(found or _t(NONE))
        rows.append(cells)
    return [_table([label for _, label in VALUATION_COLUMNS], rows, numeric=[2, 3, 4], title="Valuation reports")]


def _fact_line(fact) -> CamText:
    if fact.text:
        return _t(fact.text, evidence_of(fact.inputs))
    return _t(("Not worked out: " + _join(fact.missing)) if fact.missing else NONE)


def _one_valuation(d: LapDraft, p: LapProperty, valued: np_.Valued) -> list[CamBlock]:
    used = (f"{rupees(valued.value)} ({valued.note})" if valued.value is not None
            else "Not worked out: " + _join(valued.missing))
    ltv = d.part("ltv", p.key)
    rows = [("Value used", _t(used, evidence_of(valued.inputs))),
            ("Variance between the reports", _fact_line(np_.valuation_variance_pct(d.env, p))),
            ("Residual life beyond the loan", _fact_line(np_.residual_life_margin_years(d.env, p))),
            ("Loan to value", _t(f"{actual(ltv).text} · {judged(ltv).text}", actual(ltv).citations))]
    return [_subheading(d.property_label(p)), *_valuations(d, p), _facts(rows)]


def valuation(d: LapDraft) -> list[CamBlock]:
    if not d.properties:
        return [_note("No property is on the case.")]
    blocks: list[CamBlock] = []
    for valued in np_.ltv_summary(d.env):
        blocks += _one_valuation(d, valued.prop, valued)
    ltv = d.norm("ltv")
    if ltv is not None and len(d.properties) > 1:
        blocks.append(_paragraph(f"Across the properties the loan to value is {actual(ltv).text}, "
                                 f"{judged(ltv).text.lower()}."))
    return blocks + norm_working(ltv)

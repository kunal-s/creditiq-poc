"""The properties' inputs to the loan against property norms (docs/lap-functional-requirements.md L-22, L-25):
the value used and the loan to value it gives, the residual life, the valuation reports and how far apart they
are, the title opinion, and the type and the PIN code the form gives.

The value used is the lower of the valuation reports on file, else the value declared on the form, and the
figure says which it is ("on declared value", L-22.5). A report whose market value still awaits review is never
set aside for the declared value: the property's inputs wait for the review."""

from __future__ import annotations

from dataclasses import dataclass, field

from .. import facts as facts_module
from ..contracts import LapProperty, NormFigure, NormInput
from ..crosschecks import _variance
from . import attribution
from .crosschecks.view import PROPERTY_TYPES, amount, text
from .norm_inputs import (Env, Fact, figure, figure_of, given, option_label, rupees, step, tenor_figure,
                          years_text)
from .required_fields import load_required_fields

inr = facts_module.inr
PERCENT = 100
MONTHS_PER_YEAR = 12
LEGAL_TYPES = {"title_search_report"}
OPINION_FIELD = "opinion"


@dataclass
class Valued:
    """One property's value used, and what the loan to value is made of."""

    prop: LapProperty
    value: float | None = None
    basis: str = "document"
    note: str | None = None
    cap_pct: float = 0.0
    inputs: list[NormInput] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    awaiting: list[str] = field(default_factory=list)
    figures: list[NormFigure] = field(default_factory=list)
    """Every value the choice was made from: each valuation report's market value, and the value declared."""

    @property
    def ready(self) -> bool:
        return self.value is not None and not self.missing and not self.awaiting

    @property
    def maximum(self) -> float:
        return (self.value or 0) * self.cap_pct / PERCENT


def valuations(env: Env, p: LapProperty):
    """The property's valuation reports with their market value read: (document, stored value, amount)."""
    found = []
    for d in env.v.of(p.key, "valuation_report"):
        stored = d.get("market_value")
        if stored is not None and (value := amount(stored.value)):
            found.append((d, stored, value))
    return found


def value_used(env: Env, p: LapProperty) -> Valued:
    reports = valuations(env, p)
    out = Valued(p, cap_pct=env.grids.ltv_cap_pct(text(p.values.get("property_type")) or None))
    stated = amount(p.values.get("declared_value_inr"))
    out.figures = [figure("Market value in the valuation report", inr(value), found=d.evidence(stored),
                          manual=stored.manual, pending=stored.pending) for d, stored, value in reports]
    if stated:
        out.figures.append(figure("Value declared on the application form", inr(stated), basis="declared"))
    if reports:
        lowest = min(reports, key=lambda r: r[2])
        out.value, out.basis = lowest[2], "document"
        out.note = ("lower of the valuation reports" if len(reports) > 1 else "valuation report")
        declared = amount(p.values.get("declared_value_inr"))
        if declared:
            out.note += f"; declared value {inr(declared)}"
        out.inputs = [given(f"value_used:{p.key}", "Value used", lowest[2], words=inr(lowest[2]),
                            found=lowest[0].evidence(lowest[1]), manual=lowest[1].manual, pending=lowest[1].pending)]
        if any(s.pending for _, s, _ in reports):
            out.awaiting = ["Market value in the valuation report"]
        return out
    unread = [d for d in env.v.of(p.key, "valuation_report")]
    if unread:
        # A report is on file but gives no market value: the declared value would hide that, so it waits.
        out.missing = ["Market value in the valuation report"]
        return out
    declared = amount(p.values.get("declared_value_inr"))
    if declared:
        out.value, out.basis, out.note = declared, "declared", "on declared value"
        out.inputs = [given(f"value_used:{p.key}", "Value used", declared, words=f"{inr(declared)} (declared)",
                            basis="declared")]
        return out
    out.missing = ["Property value"]
    return out


def ltv_summary(env: Env) -> list[Valued]:
    return env.once("values", lambda: [value_used(env, p) for p in env.v.properties])


def total_ltv(env: Env) -> tuple[float, float] | None:
    """The loan over the value of every property, and the cap the grid gives them together (each property's cap
    weighted by its value): None while any property has no value to use."""
    values = ltv_summary(env)
    if not values or not all(v.ready for v in values):
        return None
    total = sum(v.value or 0 for v in values)
    return env.loan_inr / total * PERCENT, sum(v.maximum for v in values) / total * PERCENT


def loan_to_value(env: Env, p: LapProperty) -> Fact:
    """A property's share of the loan against its value. The loan is shared across the properties in proportion to
    what each can carry (its value at its cap), so every share is held to the same relative test, and the total is
    held to the blended cap: a part passes exactly when the whole does."""
    values = ltv_summary(env)
    mine = next(v for v in values if v.prop.key == p.key)
    missing = [m for v in values for m in v.missing]
    awaiting = [m for v in values for m in v.awaiting]
    if missing or awaiting:
        return Fact(inputs=mine.inputs, missing=list(dict.fromkeys(missing)), awaiting=list(dict.fromkeys(awaiting)))
    carry = sum(v.maximum for v in values)
    share = env.loan_inr * mine.maximum / carry if carry else 0.0
    ltv = share / mine.value * PERCENT if mine.value else 0.0
    loan = figure("Loan amount", inr(env.loan_inr), basis="form")
    kind = text(p.values.get("property_type"))
    steps = [step("Value used", inr(mine.value), how=_how_valued(mine), figures=mine.figures)]
    if len(values) > 1:
        steps.append(step("Share of the loan on this property", inr(share),
                          how=f"{rupees(env.loan_inr)} × {rupees(mine.maximum)} ÷ {rupees(carry)}: the loan is shared "
                              "across the properties by what each can carry (its value at its cap)", figures=[loan]))
    else:
        steps.append(step("Loan amount", inr(env.loan_inr), figures=[loan]))
    return Fact(value=round(ltv, 4), text=f"{ltv:.1f}%", threshold=mine.cap_pct, note=mine.note,
                formula="Share of the loan ÷ Value used × 100", steps=steps,
                sum=f"{rupees(share)} ÷ {rupees(mine.value)} × 100",
                cap_basis=f"The loan-to-value grid gives {mine.cap_pct:g}% for "
                          f"{option_label('property_types', kind).lower() if kind else 'this property'} "
                          "(lap_grids.ltv)",
                inputs=[*mine.inputs, given("loan_amount", "Loan amount", env.loan_inr, words=inr(env.loan_inr),
                                            basis="form")])


def _how_valued(v: Valued) -> str:
    if v.basis == "declared":
        return "No valuation report is on file: the value declared on the application form"
    reports = [f for f in v.figures if f.basis == "document"]
    return "The lower of the valuation reports' market values" if len(reports) > 1 else \
        "The market value in the valuation report"


def residual_life_margin_years(env: Env, p: LapProperty) -> Fact:
    reports = [(d, d.get("residual_life_years")) for d in env.v.of(p.key, "valuation_report")]
    read = [(d, s, amount(s.value)) for d, s in reports if s is not None and amount(s.value) is not None]
    if not read:
        return Fact(missing=["Residual life in the valuation report"])
    d, stored, life = min(read, key=lambda r: r[2])
    tenor = env.tenor_months
    margin = life - tenor / MONTHS_PER_YEAR
    lives = [figure("Residual life in the valuation report", years_text(v), found=r.evidence(s), manual=s.manual,
                    pending=s.pending) for r, s, v in read]
    return Fact(value=round(margin, 4), text=years_text(margin), formula="Residual life − Requested tenor",
                sum=f"{years_text(life)} − {years_text(tenor / MONTHS_PER_YEAR)}",
                steps=[step("Residual life", years_text(life), figures=lives,
                            how="The shortest the valuation reports give" if len(read) > 1 else None),
                       step("Requested tenor", years_text(tenor / MONTHS_PER_YEAR), how=f"{tenor} months ÷ 12",
                            figures=[tenor_figure(env)])],
                awaiting=["Residual life"] if any(s.pending for _, s, _ in read) else [],
                inputs=[given(f"residual_life:{p.key}", "Residual life", life, words=years_text(life),
                              found=d.evidence(stored), manual=stored.manual, pending=stored.pending),
                        given("tenor_months", "Requested tenor", tenor, words=f"{tenor} months", basis="form")])


def valuation_count(env: Env, p: LapProperty) -> Fact:
    reports = env.v.of(p.key, "valuation_report")
    shown = given(f"valuation_count:{p.key}", "Valuation reports on file", len(reports),
                  words=f"{len(reports)} report{'s' if len(reports) != 1 else ''}",
                  found=[e for d in reports[:3] for e in d.evidence()])
    return Fact(value=len(reports), text=shown.text, inputs=[shown], formula="Valuation reports on file")


def valuation_variance_pct(env: Env, p: LapProperty) -> Fact:
    reports = valuations(env, p)
    if len(env.v.of(p.key, "valuation_report")) < 2:
        return Fact(not_applicable=True)
    if len(reports) < 2:
        return Fact(missing=["Market value in each valuation report"])
    high, low = max(reports, key=lambda r: r[2]), min(reports, key=lambda r: r[2])
    pct = _variance(high[2], low[2])
    inputs = [given(f"market_value:{p.key}:{i}", "Market value", r[2], words=inr(r[2]), found=r[0].evidence(r[1]),
                    manual=r[1].manual, pending=r[1].pending) for i, r in enumerate(reports[:4], start=1)]
    return Fact(value=round(pct, 4), text=f"{pct:.1f}%", inputs=inputs, formula="Highest and lowest market value apart",
                sum=f"({rupees(high[2])} − {rupees(low[2])}) ÷ {rupees(high[2])} × 100",
                steps=[step("Market value in each valuation report", how="The highest and the lowest are compared",
                            figures=[figure_of(i) for i in inputs])],
                awaiting=["Market value"] if any(i.awaiting_review for i in inputs) else [])


def property_type(env: Env, p: LapProperty) -> Fact:
    kind = text(p.values.get("property_type"))
    if not kind:
        return Fact(missing=["Property type"])
    label = option_label("property_types", kind)
    return Fact(text=label, key=kind, inputs=[given(f"property_type:{p.key}", "Property type", words=label,
                                                    basis="form")])


def property_pin(env: Env, p: LapProperty) -> Fact:
    pin = text(p.values.get("pin"))
    if not pin:
        return Fact(missing=["PIN code"])
    return Fact(text=pin, key=pin, inputs=[given(f"property_pin:{p.key}", "PIN code", words=pin, basis="form")])


def legal_documents(env: Env) -> dict[str, list]:
    """Each property's legal documents. The cross-checks attribute a property's documents of the types they read;
    the title search report is told apart the same way, by the owners it names and then the place."""
    def make() -> dict[str, list]:
        config = load_required_fields()
        names, places = config.matching("owners"), config.matching("place")
        pairs = [*(names.pairs() if names else []), ("title_search_report", "owners")]
        plain = list(env.v.plain.values())
        found = attribution.property_documents(env.root, env.v.detail, plain, PROPERTY_TYPES | LEGAL_TYPES, pairs,
                                               places.pairs() if places else [])
        read = {d.id: d for d in env.v.docs}
        return {k: [read[d.id] for d in docs if d.id in read] for k, docs in found.items()}

    return env.once("legal", make)


def title_opinion(env: Env, p: LapProperty) -> Fact:
    reports = [d for d in legal_documents(env).get(p.key, []) if "title_search_report" in d.types]
    read = [(d, d.get(OPINION_FIELD)) for d in reports]
    read = [(d, s) for d, s in read if s is not None]
    if not read:
        return Fact(missing=["Title search report with the advocate's opinion"])
    opinions = [text(s.value).lower().replace("_", " ").strip() for _, s in read]
    inputs = [of_reading_like(p, i, d, s) for i, (d, s) in enumerate(read, start=1)]
    return Fact(text="; ".join(dict.fromkeys(opinions)), values=opinions, inputs=inputs,
                awaiting=["Title opinion"] if any(s.pending for _, s in read) else [])


def of_reading_like(p: LapProperty, number: int, d, stored) -> NormInput:
    return given(f"title_opinion:{p.key}:{number}", "Advocate's opinion", words=text(stored.value),
                 found=d.evidence(stored), manual=stored.manual, pending=stored.pending)


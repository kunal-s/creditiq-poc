"""The eligibility the memo states (docs/lap-functional-requirements.md L-23, L-29 section 10): the same calculator
as the indicative figure at login (engine/lap/eligibility.py), run on the documented figures instead of the declared
ones. The income is the Income section's combined eligible monthly income, the obligations the continuing
obligations the FOIR norm uses, and each property's value the value its loan-to-value norm uses, so the limits agree
with the norms and the screens."""

from __future__ import annotations

from dataclasses import dataclass

from ...contracts import LapProperty
from .. import norm_income, norm_property as np_
from ..eligibility import Declared, DeclaredApplicant, DeclaredProperty, Result, compute
from ..labels import text
from ..norm_inputs import Fact
from .draft import LapDraft


@dataclass
class Documented:
    result: Result
    income: float | None
    obligations: Fact
    values: list[np_.Valued]
    missing: list[str]
    """What keeps a limit from being worked out from documents (the limit then stays open)."""

    @property
    def complete(self) -> bool:
        return not self.missing and self.result.complete


def _value_label(d: LapDraft, p: LapProperty) -> str:
    return f"{d.property_label(p)}: value"


def documented(d: LapDraft) -> Documented:
    def make() -> Documented:
        income = d.income.combined_monthly if d.income else None
        owed = norm_income.continuing_obligations(d.env)
        values = np_.ltv_summary(d.env)
        missing = [] if income is not None else ["Combined eligible monthly income"]
        missing += [] if owed.value is not None else (owed.missing or ["Continuing obligations"])
        missing += [_value_label(d, v.prop) for v in values if v.value is None]
        missing += [] if values else ["A property on the case"]
        # A reading still waiting for a person's review is not judged by the norms (F-17.2), nor used here.
        missing += [f"{d.property_label(v.prop)}: value awaiting review" for v in values
                    if v.value is not None and v.awaiting]
        missing += [f"{item} (awaiting review)" for item in (d.income.awaiting if d.income else [])]
        grids = d.env.grids
        # One line for the case: the Income section has already counted each applicant (role and profile), so the
        # combined figure stands under the first role whose income counts.
        counted = DeclaredApplicant(role=grids.income.roles[0], profile=None,
                                    monthly_income_inr=round(income) if income else None,
                                    monthly_obligations_inr=round(owed.value) if owed.value is not None else None)
        properties = tuple(DeclaredProperty(text(v.prop.values.get("property_type")) or None,
                                            round(v.value) if v.value else None) for v in values)
        declared = Declared(requested_inr=d.env.loan_inr, tenor_months=d.env.tenor_months, applicants=(counted,),
                            properties=properties)
        return Documented(compute(grids, declared), income, owed, values, missing)

    return d.env.once("cam:eligibility", make)

"""Loan against property: the indicative eligibility of a case, from the values declared on its form (L-05).

Reads what the form stored (the loan, each applicant's declared monthly income and instalments, each
property's declared value) and runs the calculator of L-23 (engine/lap/eligibility.py) under the policy of
config/lap_policy.yaml. Computed on each request, never stored, never part of the CAM.
"""

from __future__ import annotations

import sqlite3

from ..contracts import EligibilityLimit, IndicativeEligibility
from ..contracts.lap import FormValue
from . import read
from .eligibility import Declared, DeclaredApplicant, DeclaredProperty, Limit, compute
from .policy import LapPolicy, load_policy


def _amount(value: FormValue) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _text(value: FormValue) -> str | None:
    return value if isinstance(value, str) and value else None


def indicative(conn: sqlite3.Connection, case_id: str, policy: LapPolicy | None = None) -> IndicativeEligibility | None:
    """The indicative eligibility of a LAP case; None for a case not created from the form."""
    lap = read.lap_case(conn, case_id)
    if lap is None:
        return None
    declared = Declared(
        requested_inr=_amount(lap.loan.get("loan_amount_inr")) or 0,
        tenor_months=_amount(lap.loan.get("tenor_months")),
        applicants=tuple(DeclaredApplicant(role=a.role, profile=a.profile,
                                           monthly_income_inr=_amount(a.values.get("monthly_income_inr")),
                                           monthly_obligations_inr=_amount(a.values.get("monthly_obligations_inr")))
                         for a in lap.applicants),
        properties=tuple(DeclaredProperty(property_type=_text(p.values.get("property_type")),
                                          value_inr=_amount(p.values.get("declared_value_inr")))
                         for p in lap.properties),
    )
    result = compute(policy or load_policy(), declared)
    return IndicativeEligibility(
        case_id=case_id, requested_inr=result.requested_inr, eligible_inr=result.eligible_inr, binding=result.binding,
        shortfall_inr=result.shortfall_inr, headroom_inr=result.headroom_inr,
        below_product_minimum=result.below_product_minimum, limits=[_limit(lim) for lim in result.limits],
        roi_pct=result.roi_pct, tenor_months=result.tenor_months, emi_per_lakh_inr=result.emi_per_lakh_inr,
        foir_pct=result.foir_pct, complete=result.complete)


def _limit(limit: Limit) -> EligibilityLimit:
    return EligibilityLimit(id=limit.id, limit_inr=limit.limit_inr, missing=list(limit.missing), detail=limit.detail)

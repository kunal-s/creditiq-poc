"""Loan against property: the eligibility calculator (docs/lap-functional-requirements.md L-23).

Pure arithmetic over declared values and the policy (config/lap_policy.yaml): no database, no clock, no
model. Each constraint gives the loan it allows; the eligible loan is the lowest, the binding constraint is the
one that gives it, and the request is compared with the others. This module runs the constraints that need only
declared values (L-05): the request, FOIR, LTV, loan to income and the product's minimum and maximum. Tenor by
age, the program cap and the BT rule need documents and come with the credit computation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .policy import LapPolicy

LAKH = 100_000
MONTHS_PER_YEAR = 12
PERCENT = 100
ORDER = ("requested", "foir", "ltv", "loan_to_income", "product")
"""The order limits are listed in, and the order a tie is broken in."""
EPSILON = 1e-6


@dataclass(frozen=True)
class DeclaredApplicant:
    role: str
    profile: str | None
    monthly_income_inr: int | None = None
    monthly_obligations_inr: int | None = None


@dataclass(frozen=True)
class DeclaredProperty:
    property_type: str | None
    value_inr: int | None = None


@dataclass(frozen=True)
class Declared:
    requested_inr: int
    tenor_months: int | None
    applicants: tuple[DeclaredApplicant, ...]
    properties: tuple[DeclaredProperty, ...]


@dataclass(frozen=True)
class Limit:
    id: str
    limit_inr: int | None
    missing: tuple[str, ...] = ()
    detail: dict[str, float | int | str] = field(default_factory=dict)


@dataclass(frozen=True)
class Result:
    requested_inr: int
    eligible_inr: int
    binding: str
    shortfall_inr: int
    headroom_inr: int
    below_product_minimum: bool
    limits: tuple[Limit, ...]
    roi_pct: float
    tenor_months: int
    emi_per_lakh_inr: int
    foir_pct: float | None
    complete: bool


def emi_per_lakh(roi_pct: float, months: int) -> float:
    """The monthly instalment on one lakh at the annual rate, reducing balance: P r (1+r)^n / ((1+r)^n - 1)."""
    r = roi_pct / PERCENT / MONTHS_PER_YEAR
    growth = (1 + r) ** months
    return LAKH * r * growth / (growth - 1)


def _floor(x: float) -> int:
    return math.floor(x + EPSILON)


def _counted(policy: LapPolicy, applicants: tuple[DeclaredApplicant, ...]) -> list[DeclaredApplicant]:
    """The applicants whose income and obligations count (L-23.1): by role, and not of an excluded profile."""
    return [a for a in applicants if a.role in policy.income.roles and a.profile not in policy.income.excluded_profiles]


def _foir(policy: LapPolicy, counted: list[DeclaredApplicant], per_lakh: float) -> tuple[Limit, float | None]:
    income = sum(a.monthly_income_inr or 0 for a in counted)
    if income <= 0:
        return Limit("foir", None, ("income",)), None
    cap = policy.foir_cap_pct(income)
    owed = sum(a.monthly_obligations_inr or 0 for a in counted)
    capacity = cap / PERCENT * income - owed
    limit = max(0, _floor(capacity / per_lakh * LAKH))
    return Limit("foir", limit, detail={"cap_pct": cap, "income_monthly_inr": income, "obligations_monthly_inr": owed,
                                        "capacity_monthly_inr": max(0, _floor(capacity))}), cap


def _ltv(policy: LapPolicy, properties: tuple[DeclaredProperty, ...]) -> Limit:
    valued = [p for p in properties if p.value_inr]
    if not valued:
        return Limit("ltv", None, ("property_value",))
    total = sum(_floor((p.value_inr or 0) * policy.ltv_cap_pct(p.property_type) / PERCENT) for p in valued)
    caps = {policy.ltv_cap_pct(p.property_type) for p in valued}
    detail: dict[str, float | int | str] = {"value_inr": sum(p.value_inr or 0 for p in valued), "properties": len(valued)}
    if len(caps) == 1:
        detail["cap_pct"] = caps.pop()
    return Limit("ltv", total, ("property_value",) if len(valued) < len(properties) else (), detail)


def _loan_to_income(policy: LapPolicy, counted: list[DeclaredApplicant]) -> Limit:
    income = sum(a.monthly_income_inr or 0 for a in counted)
    if income <= 0:
        return Limit("loan_to_income", None, ("income",))
    annual = income * MONTHS_PER_YEAR
    return Limit("loan_to_income", _floor(policy.loan_to_income.multiple * annual),
                 detail={"multiple": policy.loan_to_income.multiple, "annual_income_inr": annual})


def compute(policy: LapPolicy, declared: Declared) -> Result:
    months = declared.tenor_months or policy.tenor.default_months
    per_lakh = emi_per_lakh(policy.roi.annual_pct, months)
    counted = _counted(policy, declared.applicants)
    foir, foir_cap = _foir(policy, counted, per_lakh)
    limits = {
        "requested": Limit("requested", declared.requested_inr),
        "foir": foir,
        "ltv": _ltv(policy, declared.properties),
        "loan_to_income": _loan_to_income(policy, counted),
        "product": Limit("product", policy.product.max_inr,
                         detail={"min_inr": policy.product.min_inr, "max_inr": policy.product.max_inr}),
    }
    ordered = [limits[i] for i in ORDER]
    worked = [lim for lim in ordered if lim.limit_inr is not None]
    lowest = min(worked, key=lambda lim: (lim.limit_inr, ORDER.index(lim.id)))
    others = [lim.limit_inr for lim in worked if lim.id != "requested"]
    allowed = min(others)  # the product's maximum is always there
    return Result(
        requested_inr=declared.requested_inr, eligible_inr=lowest.limit_inr or 0, binding=lowest.id,
        shortfall_inr=max(0, declared.requested_inr - allowed), headroom_inr=max(0, allowed - declared.requested_inr),
        below_product_minimum=(lowest.limit_inr or 0) < policy.product.min_inr, limits=tuple(ordered),
        roi_pct=policy.roi.annual_pct, tenor_months=months, emi_per_lakh_inr=round(per_lakh), foir_pct=foir_cap,
        complete=all(lim.limit_inr is not None and not lim.missing for lim in ordered),
    )

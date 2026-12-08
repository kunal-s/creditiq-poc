"""The loan against property income programs (docs/lap-functional-requirements.md L-20): how each applicant's
eligible monthly income is worked out under each program their documents support, and the other income added to it.
Authored in config/lap_income_programs.yaml and published as the section `lap_income_programs`; engine/lap/income.py
reads the version published.

The programs and other-income lines are fixed by name, because each has its own working in the engine; what the
configuration governs is who each applies to, the words its figures are found by, and every factor. Each factor
carries `status`: `provisional` until the bank's credit policy for loan against property gives the value, then
`confirmed`. That the profiles and other-income lines named here are ones the form offers, and that every label is a
key of terminology/rbl.yaml, is checked by engine/lap/income_config.py (`income_problems`), at publish and when read.

This module imports nothing of schema.py, which imports it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FactorStatus = Literal["provisional", "confirmed"]
MAX_PCT = 100
MAX_MONTHS = 36
MAX_YEARS = 3
LAST_SAFE_DAY = 28
"""A balance day every month has."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Share(_Strict):
    """A percentage of a figure that is counted."""

    value: float = Field(gt=0, le=MAX_PCT)
    status: FactorStatus


class Months(_Strict):
    value: int = Field(ge=1, le=MAX_MONTHS)
    status: FactorStatus


class Years(_Strict):
    value: int = Field(ge=1, le=MAX_YEARS)
    status: FactorStatus


class Multiple(_Strict):
    value: float = Field(gt=0)
    status: FactorStatus


class ResidualMonths(_Strict):
    value: int = Field(ge=0, le=MAX_MONTHS * 10)
    status: FactorStatus


class Printed(_Strict):
    """A row of a return's computation, found by its printed label (the label folded as statement lines are)."""

    wordings: list[str] = Field(min_length=1)
    excluding: list[str] = Field(default_factory=list)
    table: str = "income_computation"
    column: str = "amount"
    label: str = "particulars"


class _Program(_Strict):
    label: str = Field(min_length=1)
    """A key of terminology/rbl.yaml."""
    profiles: list[str] = Field(min_length=1)
    """The applicant profiles of the form the program applies to."""


class Salaried(_Program):
    statutory_deductions: list[str] = Field(min_length=1)
    """Words naming a statutory deduction in a slip's deductions table (provident fund, professional tax, TDS)."""
    variable_pay_words: list[str] = Field(default_factory=list)
    """Words naming an earning that is variable pay (incentive, bonus)."""
    excluded_pay_words: list[str] = Field(default_factory=list)
    """Words naming an earning that is not counted at all (a reimbursement, a one-time payment)."""
    variable_pay_share_pct: Share
    variable_pay_months: Months


class SelfEmployed(_Program):
    years: Years
    """How many of the latest assessment years are averaged."""
    profit: Printed
    """The profit the return's computation starts from, before the year's tax."""
    depreciation: Printed
    partner_remuneration: Printed
    partner_interest: Printed
    firm_profiles: list[str] = Field(default_factory=list)
    """Profiles whose return adds back what it pays its partners (remuneration and interest)."""
    partner_profiles: list[str] = Field(default_factory=list)
    """When an applicant of one of these profiles also counts on the case, a firm's payments to its partners are
    not added back: the partner's own return counts them (L-20.5)."""


class Banking(_Program):
    variant: Literal["credit_summation", "average_balance"]
    """credit_summation: eligible income is the month's credits times the margin. average_balance: an instalment
    capacity, the average balance divided by the multiple (L-20.1)."""
    months: Months
    credit_margin_pct: Share
    balance_multiple: Multiple
    balance_days: list[int] = Field(min_length=1)

    @model_validator(mode="after")
    def _days(self) -> "Banking":
        if any(not 1 <= d <= LAST_SAFE_DAY for d in self.balance_days) or len(set(self.balance_days)) != len(
                self.balance_days):
            raise ValueError(f"balance_days: each a different day from 1 to {LAST_SAFE_DAY}")
        return self


class _Line(_Strict):
    label: str = Field(min_length=1)
    """A key of terminology/rbl.yaml."""
    share_counted_pct: Share
    documents: list[str] = Field(min_length=1)
    """The document types whose presence brings the line in, besides a declaration on the form."""


class Rental(_Line):
    min_residual_months: ResidualMonths
    """An agreement with less of its term left at the case's as-of date is not counted."""


class Agricultural(_Line):
    cap_pct: Share
    """The most of the applicant's total eligible income the line may make up."""
    in_return: Printed
    """The agricultural income the return states (exempt income)."""


class Commission(_Line):
    months: Months
    words: list[str] = Field(min_length=1)
    """Words naming a commission credit in a bank statement's narration."""


class Programs(_Strict):
    salaried: Salaried
    self_employed: SelfEmployed
    banking: Banking


class OtherIncome(_Strict):
    rental: Rental
    agricultural: Agricultural
    commission: Commission


class LapIncomeSection(_Strict):
    programs: Programs
    other_income: OtherIncome

    def labels(self) -> list[tuple[str, str]]:
        """(where, terminology key) of every label."""
        found = [(f"programs.{name}.label", p.label) for name, p in self.programs]
        return found + [(f"other_income.{name}.label", line.label) for name, line in self.other_income]

    def profiles(self) -> list[tuple[str, str]]:
        """(where, profile) of every profile named."""
        found = [(f"programs.{name}.profiles", p) for name, prog in self.programs for p in prog.profiles]
        se = self.programs.self_employed
        found += [("programs.self_employed.firm_profiles", p) for p in se.firm_profiles]
        return found + [("programs.self_employed.partner_profiles", p) for p in se.partner_profiles]

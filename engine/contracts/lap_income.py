"""Loan against property: each applicant's income by program (docs/lap-functional-requirements.md L-20;
engine/lap/income.py). Every program whose documents are on file is worked out with its working; the analyst applies
one per applicant and includes or leaves out each other-income line, each with a reason kept in the decision log."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import Evidence

REASON_MIN = 3
REASON_MAX = 500

IncomeMeasure = Literal["income", "instalment_capacity"]
"""What a program gives: an eligible monthly income, or (the banking surrogate on the average balance) the monthly
instalment the applicant can carry."""
ProgramStatus = Literal["computed", "incomplete"]


class IncomeFigure(BaseModel):
    """One input figure of a working, with the document and page it was read from (L-20.2)."""

    label: str
    value: float | None = None
    text: str
    document: str | None = None
    """The document it was read from, as the screens name it ("Salary slip (slip-sep.pdf)")."""
    evidence: list[Evidence]
    awaiting_review: bool
    relies_on_manual: bool


class IncomeFactor(BaseModel):
    """A configured factor of a working, with its configuration key and value (L-20.2)."""

    key: str
    """Where it is set: "lap_income_programs.programs.salaried.variable_pay_share_pct"."""
    label: str
    value: float
    text: str
    provisional: bool


class IncomeStep(BaseModel):
    """One line of the arithmetic, in the order it is done."""

    label: str
    value: float
    text: str


class IncomeProgram(BaseModel):
    """One program (or other-income line) worked out for one applicant."""

    id: str
    label: str
    measure: IncomeMeasure
    status: ProgramStatus
    monthly: float | None = None
    monthly_text: str | None = None
    formula: str
    figures: list[IncomeFigure]
    factors: list[IncomeFactor]
    steps: list[IncomeStep]
    missing: list[str]
    """What is not on file (or not read) for the program to be worked out (L-20.3)."""
    awaiting: list[str]
    """Figures it rests on that still wait for a person's review (F-17.2)."""
    notes: list[str]


class IncomeChoiceRecord(BaseModel):
    """A person's choice as the decision log keeps it."""

    choice: str
    """A program id or "not_considered"; for an other-income line, "included" or "excluded"."""
    reason: str
    by: str
    at: str


class OtherIncomeLine(BaseModel):
    program: IncomeProgram
    declared: bool
    """Declared on the application form."""
    included: bool
    proposed: bool
    """The engine's proposal: no person has chosen."""
    choice: IncomeChoiceRecord | None = None
    counted: float | None = None
    """What is added to the applicant's income: none when left out or not worked out; capped for agricultural
    income."""
    counted_text: str | None = None


class ApplicantIncome(BaseModel):
    key: str
    name: str
    role_label: str
    profile: str | None = None
    profile_label: str | None = None
    programs: list[IncomeProgram]
    proposed: str | None = None
    """The program with the highest documented income, the engine's proposal (none when none is worked out)."""
    applied: str | None = None
    """The program applied: the person's choice, else the proposal; "not_considered" when the person set the
    applicant's income aside."""
    chosen: bool
    choice: IncomeChoiceRecord | None = None
    other_income: list[OtherIncomeLine]
    monthly: float | None = None
    """The applicant's eligible monthly income: the program applied plus the other income included."""
    monthly_text: str | None = None
    instalment_capacity: float | None = None
    missing: list[str]
    notes: list[str]


class NotCounted(BaseModel):
    key: str
    name: str
    reason: str


class LapIncomeAssessment(BaseModel):
    case_id: str
    config_version: str
    applicants: list[ApplicantIncome]
    not_counted: list[NotCounted]
    combined_monthly: float | None = None
    """The sum over the applicants of their eligible income (L-20.5); none while one of them has none."""
    combined_text: str | None = None
    instalment_capacity: float | None = None
    instalment_capacity_text: str | None = None
    missing: list[str]
    awaiting: list[str]
    provisional: bool
    """A factor of the programs used is still provisional."""


class LapIncomeChoice(BaseModel):
    """The analyst's choice for one applicant (L-20.4, L-20.1a), with the reason kept in the decision log."""

    target: Literal["program", "other_income"]
    program: str = Field(min_length=1)
    """target program: the program applied, or "not_considered"; target other_income: the line."""
    included: bool | None = None
    """target other_income: whether the line is added."""
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)

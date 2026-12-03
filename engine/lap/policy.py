"""Loan against property: the policy values of the indicative eligibility (config/lap_policy.yaml; L-05, L-23).

Bootstrap configuration like config/lap_intake.yaml: checked when first read, so a value out of range or a
list naming a role or a property type the form does not offer stops the engine at start. Read-only; never the
configuration writer (CLAUDE.md rule 4)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..config import REPO_ROOT
from .config import load_lap_config

PATH = REPO_ROOT / "config" / "lap_policy.yaml"
Status = Literal["provisional", "confirmed"]
MAX_PCT = 100


class PolicyError(ValueError):
    """config/lap_policy.yaml does not hold together."""


class _Group(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Status


class Roi(_Group):
    annual_pct: float = Field(gt=0, le=MAX_PCT)


class Tenor(_Group):
    default_months: int = Field(ge=1, le=480)


class Income(_Group):
    roles: list[str] = Field(min_length=1)
    excluded_profiles: list[str] = Field(default_factory=list)


class FoirBand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    from_income_inr: int = Field(ge=0)
    cap_pct: float = Field(gt=0, le=MAX_PCT)


class Foir(_Group):
    bands: list[FoirBand] = Field(min_length=1)

    @model_validator(mode="after")
    def _ascending(self) -> "Foir":
        starts = [b.from_income_inr for b in self.bands]
        if starts[0] != 0 or starts != sorted(set(starts)):
            raise ValueError("bands must start at 0 and rise, each from_income_inr once")
        return self


class Ltv(_Group):
    default_cap_pct: float = Field(gt=0, le=MAX_PCT)
    by_property_type: dict[str, float]


class LoanToIncome(_Group):
    multiple: float = Field(gt=0)


class Product(_Group):
    min_inr: int = Field(ge=0)
    max_inr: int = Field(gt=0)


class LapPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    roi: Roi
    tenor: Tenor
    income: Income
    foir: Foir
    ltv: Ltv
    loan_to_income: LoanToIncome
    product: Product

    def foir_cap_pct(self, monthly_income_inr: float) -> float:
        """The cap of the highest band the combined monthly income reaches."""
        return [b for b in self.foir.bands if monthly_income_inr >= b.from_income_inr][-1].cap_pct

    def ltv_cap_pct(self, property_type: str | None) -> float:
        return self.ltv.by_property_type.get(property_type or "", self.ltv.default_cap_pct)


def parse(raw: dict) -> LapPolicy:
    try:
        policy = LapPolicy.model_validate(raw)
    except ValidationError as e:
        raise PolicyError(f"config/lap_policy.yaml: {e}") from e
    form = load_lap_config()
    problems = []
    if policy.product.min_inr > policy.product.max_inr:
        problems.append("product.min_inr is above product.max_inr")
    problems += [f"income.roles: {r!r} is not a role of the form" for r in policy.income.roles
                 if r not in form.option_ids("roles")]
    problems += [f"income.excluded_profiles: {p!r} is not a profile of the form" for p in policy.income.excluded_profiles
                 if p not in form.option_ids("profiles")]
    problems += [f"ltv.by_property_type: {t!r} is not a property type of the form" for t, cap in
                 policy.ltv.by_property_type.items() if t not in form.option_ids("property_types")
                 or not 0 < cap <= MAX_PCT]
    if problems:
        raise PolicyError("config/lap_policy.yaml: " + "; ".join(problems))
    return policy


@lru_cache
def load_policy() -> LapPolicy:
    return parse(yaml.safe_load(PATH.read_text(encoding="utf-8")))

"""The loan against property grids (docs/lap-functional-requirements.md L-05, L-21.5, L-22.5, L-23): the rate an
instalment is turned into a loan at, the default tenor, whose income counts, the FOIR bands, the LTV caps by
property type, the loan-to-income multiple and the product's loan range. Authored in config/lap_grids.yaml and
published as the section `lap_grids`, so the indicative figure at login and the norms (`threshold_from` in
`PolicySection.lap`) read one versioned copy. The bank's own values come in through `--private-config`.

Every group carries `status`: `provisional` until the bank's credit policy for loan against property gives the
value, then `confirmed`. That the roles, profiles and property types named here are ones the form offers is
checked against config/lap_intake.yaml by engine/lap/policy.py (`grid_problems`), at publish and when read.

This module imports nothing of schema.py, which imports it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GridStatus = Literal["provisional", "confirmed"]
MAX_PCT = 100
MAX_TENOR_MONTHS = 480


class _Group(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: GridStatus


class Roi(_Group):
    annual_pct: float = Field(gt=0, le=MAX_PCT)


class Tenor(_Group):
    default_months: int = Field(ge=1, le=MAX_TENOR_MONTHS)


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

    @model_validator(mode="after")
    def _caps(self) -> "Ltv":
        bad = [t for t, cap in self.by_property_type.items() if not 0 < cap <= MAX_PCT]
        if bad:
            raise ValueError(f"by_property_type: a cap must be above 0 and at most {MAX_PCT}: {', '.join(bad)}")
        return self


class LoanToIncome(_Group):
    multiple: float = Field(gt=0)


class Product(_Group):
    min_inr: int = Field(ge=0)
    max_inr: int = Field(gt=0)


class LapGridsSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    roi: Roi
    tenor: Tenor
    income: Income
    foir: Foir
    ltv: Ltv
    loan_to_income: LoanToIncome
    product: Product

    @model_validator(mode="after")
    def _range(self) -> "LapGridsSection":
        if self.product.min_inr > self.product.max_inr:
            raise ValueError("product.min_inr is above product.max_inr")
        return self

    def foir_cap_pct(self, monthly_income_inr: float) -> float:
        """The cap of the highest band the combined monthly income reaches."""
        return [b for b in self.foir.bands if monthly_income_inr >= b.from_income_inr][-1].cap_pct

    def ltv_cap_pct(self, property_type: str | None) -> float:
        return self.ltv.by_property_type.get(property_type or "", self.ltv.default_cap_pct)

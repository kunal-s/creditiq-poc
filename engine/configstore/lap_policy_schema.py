"""The loan against property norms of the policy section (docs/lap-functional-requirements.md L-25).

`PolicySection.lap` holds the families, the deviation categories, the norms LN-01 to LN-17 and LDOC-01, and
the lists the bank supplies (approved property types, negative areas, restricted end uses). Business banking's
norms stay in `PolicySection.norms`; the two never mix. Each norm is a test, or a few, of one input the engine
gathers (engine/lap/norms.py): against a threshold (one for all, one per profile, or one the grids of
config/lap_grids.yaml give) or against a list. A list the bank has not supplied is `null`: the norm cannot be
evaluated for want of it, and says so.

This module imports nothing of schema.py, which imports it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

LapSource = Literal["published_policy", "regulatory", "industry_standard", "provisional", "rbl_supplied"]
LapStatus = Literal["active", "provisional"]
LapFamily = Literal["eligibility", "applicant", "bureau", "property", "legal", "documentation"]
LapScope = Literal["case", "applicant", "property"]
LapKind = Literal["min", "max", "range", "in", "not_in"]
LapUnit = Literal["x", "%", "days", "years", "inr", "count", "score"]

# What the engine gathers (engine/lap/norms.py), by the name a test gives. A test of a name not here is refused
# when the configuration is published.
LAP_INPUTS = {
    "age_at_application", "age_at_maturity", "bureau_score", "max_dpd_12m", "adverse_accounts_36m",
    "unsecured_enquiries_3m", "foir", "loan_to_income", "ltv", "vintage_years", "residual_life_margin_years",
    "property_type", "property_pin", "title_opinion", "valuation_count", "valuation_variance_pct", "loan_amount",
    "topup_pct", "end_use", "blocking_items_open",
}

# Where a threshold the norm does not hold itself is read: the grids of config/lap_grids.yaml, the loan
# amount's valuer bands (config/lap_verifications.yaml) or the product's own range.
THRESHOLD_SOURCES = {"foir_grid", "ltv_grid", "loan_to_income_grid", "product_range", "valuer_bands"}

# The lists the bank supplies; a norm of kind in or not_in names one.
LAP_LISTS = {"approved_property_types", "negative_pins", "restricted_end_uses"}

# The grids' own inputs (LN-07 and LN-08 read the caps the indicative eligibility reads).
GRID_INPUTS = {"foir_grid": "foir", "ltv_grid": "ltv", "loan_to_income_grid": "loan_to_income"}


class LapDeviationCategory(BaseModel):
    key: str
    label: str


class LapList(BaseModel):
    """A list the bank supplies. `values: null` is a list not supplied."""

    label: str
    values: list[str] | None = None
    source: LapSource
    status: LapStatus
    note: str | None = None


class LapTest(BaseModel):
    """One comparison of an input: a number against a threshold (min, max or a range), or a value against a list."""

    input: str
    kind: LapKind
    unit: LapUnit | None = None
    threshold: float | None = None
    """min and max: the one threshold; range: the lower end."""
    threshold_max: float | None = None
    """range: the upper end."""
    by_profile: dict[str, float] | None = None
    """A threshold for each profile of the applicant (config/lap_intake.yaml `profiles`); a profile not named is
    not tested."""
    threshold_from: str | None = None
    """One of THRESHOLD_SOURCES: the threshold is not held here."""
    from_list: str | None = None
    """in and not_in: the name of one of LAP_LISTS, a list the bank supplies."""
    values: list[str] | None = None
    """in and not_in: the values themselves, where the norm holds them (the title opinions it accepts)."""
    label: str | None = None
    """What the test is called when the norm has more than one."""


class LapNorm(BaseModel):
    id: str
    family: LapFamily
    label: str
    scope: LapScope = "case"
    """case: one result; applicant or property: a part for each, and the result is the worst part."""
    category: str
    tests: list[LapTest] = Field(min_length=1)
    roles: list[str] | None = None
    """applicant scope: the roles tested (None: those whose income counts, `income.roles` of the grids)."""
    profiles: list[str] | None = None
    """applicant scope: only applicants of these profiles."""
    case_types: list[str] | None = None
    """Only cases of these types (config/lap_intake.yaml `case_types`)."""
    source: LapSource
    status: LapStatus
    note: str | None = None
    pd_question: str | None = None
    pd_gap_question: str | None = None
    pd_gap: Literal["ask", "skip"] = "ask"

    @model_validator(mode="after")
    def _shape(self) -> "LapNorm":
        for test in self.tests:
            if test.kind in ("in", "not_in") and (test.from_list is None) == (test.values is None):
                raise ValueError(f"{self.id}: a test of kind {test.kind} names a list or gives values, not both")
        return self


class LapNormsConfig(BaseModel):
    """`policy.lap`: the loan against property norms."""

    families: list[LapFamily]
    """The families in the order the page shows them."""
    deviation_categories: list[LapDeviationCategory]
    lists: dict[str, LapList]
    norms: list[LapNorm]
    bureau: dict[str, list[str]] = Field(default_factory=dict)
    """The words the bureau norms read an account or an enquiry by: `adverse_status` (written off, settled, ...)
    and `secured_purpose` (an enquiry for these is not unsecured)."""
    income: dict[str, list[str]] = Field(default_factory=dict)
    """`statutory_deductions`: the words a salary slip's deductions are statutory by (documented income, N6)."""
    vintage_sources: dict[str, list[str]] = Field(default_factory=dict)
    """By profile, the document fields employment or business vintage is read from, as <type>.<field>, the
    first with a date winning (LN-10)."""
    pd_questions: dict[str, str] = Field(default_factory=dict)
    """Per family, what to ask the applicant about a deviation; may use {label}, {scope}, {actual}, {required}."""


def lap_problems(lap: LapNormsConfig, *, profiles: set[str], roles: set[str], case_types: set[str],
                 property_types: set[str], end_uses: set[str]) -> list[str]:
    """What is wrong with the loan against property norms, one problem per line."""
    problems: list[str] = []
    where = "policy.lap"
    categories = {c.key for c in lap.deviation_categories}
    ids = [n.id for n in lap.norms]
    if len(ids) != len(set(ids)):
        problems.append(f"{where}: duplicate norm ids")
    if len(categories) != len(lap.deviation_categories):
        problems.append(f"{where}: duplicate deviation categories")
    problems += [f"{where}.families: {f!r} has no norm" for f in lap.families if f not in {n.family for n in lap.norms}]
    for norm in lap.norms:
        at = f"{where}.norms.{norm.id}"
        if norm.family not in lap.families:
            problems.append(f"{at}: family {norm.family!r} is not one of the families")
        if norm.category not in categories:
            problems.append(f"{at}: unknown deviation category {norm.category!r}")
        problems += [f"{at}: unknown profile {p!r}" for p in [*(norm.profiles or [])] if p not in profiles]
        problems += [f"{at}: unknown role {r!r}" for r in (norm.roles or []) if r not in roles]
        problems += [f"{at}: unknown case type {c!r}" for c in (norm.case_types or []) if c not in case_types]
        for test in norm.tests:
            problems += _test_problems(at, test, lap, profiles)
    for key, listed in lap.lists.items():
        if key not in LAP_LISTS:
            problems.append(f"{where}.lists: unknown list {key!r}")
        if listed.values is not None and key == "approved_property_types":
            problems += [f"{where}.lists.{key}: {v!r} is not a property type of the form" for v in listed.values
                         if v not in property_types]
        if listed.values is not None and key == "restricted_end_uses":
            problems += [f"{where}.lists.{key}: {v!r} is not an end use of the form" for v in listed.values
                         if v not in end_uses]
    return problems


def _test_problems(at: str, test: LapTest, lap: LapNormsConfig, profiles: set[str]) -> list[str]:
    problems = []
    if test.input not in LAP_INPUTS:
        problems.append(f"{at}: unknown input {test.input!r}")
    if test.threshold_from is not None and test.threshold_from not in THRESHOLD_SOURCES:
        problems.append(f"{at}: unknown threshold source {test.threshold_from!r}")
    if test.from_list is not None and test.from_list not in lap.lists:
        problems.append(f"{at}: unknown list {test.from_list!r}")
    problems += [f"{at}: by_profile names unknown profile {p!r}" for p in (test.by_profile or {}) if p not in profiles]
    if test.kind in ("min", "max"):
        given = [test.threshold is not None, test.by_profile is not None, test.threshold_from is not None]
        if sum(given) != 1:
            problems.append(f"{at}: a {test.kind} test takes exactly one of threshold, by_profile, threshold_from")
    if test.kind == "range" and test.threshold_from is None and (test.threshold is None or test.threshold_max is None):
        problems.append(f"{at}: a range test takes threshold and threshold_max, or threshold_from")
    if test.kind == "range" and test.threshold is not None and test.threshold_max is not None \
            and test.threshold > test.threshold_max:
        problems.append(f"{at}: the range's lower end is above its upper end")
    return problems

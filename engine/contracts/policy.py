"""Policy norms and deviations (FRD F-20)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import Evidence
from .outputs import CellWorking


class NormComponent(BaseModel):
    """One line a derived figure was summed from, with the sign it carried (F-20.2).

    `net worth = share capital + reserves and surplus` shows as two components, each with the
    figure read from the statement and the page it was read from."""

    label: str
    sign: int
    """+1 added, -1 subtracted."""
    value: float
    evidence: list[Evidence] = Field(default_factory=list)
    working: CellWorking | None = None
    """How this line was read, and what an edit of it names."""


class NormInput(BaseModel):
    """One source figure a norm used, with where it came from (F-20.2)."""

    name: str
    label: str
    value: float | None
    evidence: list[Evidence] = Field(default_factory=list)
    relies_on_manual: bool = False
    awaiting_review: bool = False
    """A figure it rests on is still waiting for a person's review (F-17.2)."""
    basis: Literal["document", "case", "checklist", "statements_coverage", "not_requested", "declared", "form"] = "document"
    """Where a figure without a document page comes from: the case header, the checklist,
    statements that show no instalments, or no term loan requested; for a loan against property case, a value the
    applicant declared on the form (`declared`: a property's value before a valuation report is read) or a figure
    of the application form (`form`: the loan, the case type, the end use)."""
    text: str | None = None
    """A value that is words, not a number (a title opinion, a property type, an end use)."""
    refs: list[str] = Field(default_factory=list)
    """basis checklist: the open blocking checklist item ids."""
    components: list[NormComponent] = Field(default_factory=list)
    """For a figure derived by summing statement lines, the lines it came from. Empty for a
    figure the statement prints itself."""
    statement: bool = False
    """A figure read from the audited statements: written in the unit set for financial figures."""
    working: CellWorking | None = None
    """For a statement figure: how it was read (page, unit, nil or not printed, a person's edit) and, on
    the lines the statement prints, what an edit of it names."""


class NormFigure(BaseModel):
    """One figure a step of a loan against property norm's working used (L-25): its value as written and where it
    came from. A figure read from a document names the document as the screens name it and carries the page and
    the printed line (`evidence`); any other says which it is: the application form, the appraisal itself, the
    checklist, or the configuration, with the key it is set at."""

    label: str
    text: str
    document: str | None = None
    """The document it was read from ("Income tax return (itr-2026.pdf)")."""
    evidence: list[Evidence] = Field(default_factory=list)
    basis: Literal["document", "form", "declared", "case", "checklist", "configuration"] = "document"
    key: str | None = None
    """basis configuration: where the value is set ("lap_grids.roi.annual_pct")."""
    relies_on_manual: bool = False
    awaiting_review: bool = False


class NormStep(BaseModel):
    """One step of how a loan against property norm reached its figure, in the order it is done (L-25)."""

    label: str
    text: str | None = None
    """The step's result as the screens write it."""
    how: str | None = None
    """The arithmetic with the case's own figures ("INR 24,300 + INR 21,900"), or how the figure was chosen."""
    figures: list[NormFigure] = Field(default_factory=list)
    steps: list[NormStep] = Field(default_factory=list)
    """The steps it rests on: each applicant's income under the combined income."""


NormOutcome = Literal["pass", "deviation", "cannot_evaluate", "not_applicable"]
NormBand = Literal["within", "marginal", "outside"]
NormFamily = Literal["eligibility", "ratios", "security_cover", "documentation", "applicant", "bureau", "property", "legal"]
NormReason = Literal["zero_denominator", "denominator_not_positive", "awaiting_review", "list_not_supplied"]


class NormPart(BaseModel):
    """One applicant's or one property's result of a loan against property norm (L-25.2); the norm's result is
    the worst of its parts: a deviation, then cannot evaluate, then met."""

    key: str
    """The applicant's or the property's key on the case (a1, p1)."""
    label: str
    """Who or what: the applicant's name, the property as the checklist names it."""
    outcome: NormOutcome
    required: str
    actual_text: str | None = None
    actual: float | None = None
    basis_note: str | None = None
    """How the figure was reached, where it matters: "on declared value", "lower of two valuations"."""
    inputs: list[NormInput] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    reason: NormReason | None = None
    reason_inputs: list[str] = Field(default_factory=list)
    sum_text: str | None = None
    """The formula with this part's own figures ("5 Sep 1979 to 7 Dec 2041")."""
    threshold_basis: str | None = None
    """Where the value it is held to comes from, where it is not the norm's one threshold."""
    steps: list[NormStep] = Field(default_factory=list)
    """How this part's figure was reached, step by step, each figure with its document, page and printed line."""


class NormResult(BaseModel):
    id: str
    family: NormFamily
    label: str
    formula: str
    """The expression as configured, in words where the ratio gives them."""
    required: str
    """e.g. "at least 1.20x"."""
    comparator: Literal["min", "max"] = "min"
    """Which way the threshold runs, so the screens can write the test as a comparison:
    min reads "actual >= threshold", max reads "actual <= threshold"."""
    threshold_text: str | None = None
    """The threshold on its own, formatted as the screens write a value ("1.20x")."""
    actual: float | None = None
    unit: str | None = None
    outcome: NormOutcome
    category: str
    category_label: str
    inputs: list[NormInput] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    """For cannot evaluate: the inputs not on file (F-20.3)."""
    reason: NormReason | None = None
    """Why a norm with every input on file has no ordinary result; list_not_supplied: the list the norm tests
    against is one the bank has not supplied."""
    reason_inputs: list[str] = Field(default_factory=list)
    """The input labels the reason names."""
    actual_text: str | None = None
    """The actual value as the screens, the CAM and the PD note write it."""
    definition: str | None = None
    """The conventional definition of a ratio norm; `formula` is the expression evaluated."""
    source: str | None = None
    """The norm's provenance tag (provisional, rbl_supplied, ...)."""
    note: str | None = None
    provisional: bool = False
    band: NormBand | None = None
    """For a ratio norm with a result: within the acceptable threshold, past it but within the
    configured marginal value, or past that too. None where the norm has no ratio or no result."""
    marginal_text: str | None = None
    """The ratio's configured marginal value, formatted as the screens write a value."""
    ratio: str | None = None
    """The ratio's key, which names its row in the spread (the same ratio year by year)."""
    threshold: float | None = None
    marginal: float | None = None
    """The norm's acceptable and marginal values as numbers, for the screens to place an actual between them."""
    scope: Literal["case", "applicant", "property"] = "case"
    """Loan against property: what the norm is tested on; for applicant and property a part each."""
    parts: list[NormPart] = Field(default_factory=list)
    """Loan against property: the result for each applicant or property (or, for the loan to value, each property
    of the case's total). The norm's own outcome is the worst of them."""
    sum_text: str | None = None
    """Loan against property, a norm tested on the case: the formula with the case's own figures
    ("(INR 46,200 + INR 1,76,864) ÷ INR 4,35,500 × 100")."""
    threshold_basis: str | None = None
    """Loan against property: where the value the norm is held to comes from ("the FOIR grid gives 65% from a
    combined monthly income of INR 1.00 lakh")."""
    steps: list[NormStep] = Field(default_factory=list)
    """Loan against property, a norm tested on the case: how the figure was reached, step by step, each figure
    with its document, page and printed line. A norm tested on applicants or properties carries them on its parts."""


class PolicyCounts(BaseModel):
    """Norms by outcome."""

    deviations: int = 0
    cannot_evaluate: int = 0
    passed: int = 0
    not_applicable: int = 0


class PolicyGroup(BaseModel):
    """One family of norms as the Policy page's overview shows it (F-20)."""

    family: NormFamily
    norms: int
    """Configured norms in the family (none for security cover until a valuation document is in scope)."""
    counts: PolicyCounts
    status: Literal["deviation", "cannot_evaluate", "clear", "no_norms"]
    """deviation: a norm deviates; cannot_evaluate: none deviates but one cannot be evaluated; clear:
    every norm passed or did not apply; no_norms: the family has no norm."""
    highlights: list[str] = Field(default_factory=list)
    """Up to three norm ids for the overview: deviations, then norms that cannot be evaluated, then passed ones."""


class PolicyAssessment(BaseModel):
    case_id: str
    period: str | None
    """The financial year the financial inputs come from."""
    product: Literal["bbg", "lap"] = "bbg"
    """Which product's norms these are."""
    norms: list[NormResult]
    config_version: str | None = None
    counts: PolicyCounts = Field(default_factory=PolicyCounts)
    groups: list[PolicyGroup] = Field(default_factory=list)
    """The families in the order the page shows them: eligibility, ratios, documentation, security cover."""

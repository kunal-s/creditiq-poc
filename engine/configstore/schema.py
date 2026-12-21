"""Pydantic schemas for each versioned config section.

Every section here is runtime policy: what the pipeline, the rule engine and
the checklist derivation consult. It is published as an immutable version,
never edited in place (docs/functional-requirements.md F-00). Contrast with
config/roles.yaml, which is deployment bootstrap config read directly.
"""

from __future__ import annotations

import ast
import re
import string
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from ..units import DEFAULT_UNIT, DisplayUnit
from ..xv_config import VerificationFieldsConfig
from .lap_grids_schema import LapGridsSection
from .lap_income_schema import LapIncomeSection
from .lap_policy_schema import LapNormsConfig, lap_problems

# Provenance tag: where a value comes from. "provisional" marks an interim
# value awaiting RBL's own artefact; "rbl_supplied" a value RBL supplied.
Source = Literal["published_policy", "regulatory", "industry_standard", "provisional", "rbl_supplied"]
Status = Literal["active", "provisional"]


class PolicyRatio(BaseModel):
    key: str
    label: str
    unit: Literal["x", "%", "days"]
    kind: Literal["min", "max"]
    acceptable: float
    marginal: float
    formula: str
    applies: str
    source: Source
    status: Status
    note: str
    hard_floor: str | None = None


class WorkingCapitalPolicy(BaseModel):
    mpbf_above_limit_inr: int
    """Fund-based working-capital limits above this use the MPBF method and
    need CMA data; at or below it, the turnover method (F-12.2)."""
    source: Source
    status: Status
    turnover_requirement_pct: float = 25
    """Turnover method (F-22.2): working-capital requirement as a share of projected turnover."""
    turnover_margin_pct: float = 5
    """Turnover method: the borrower's minimum margin, as a share of projected turnover."""
    mpbf_margin_pct: float = 25
    """MPBF (second method): the borrower's margin, as a share of current assets."""


# The inputs a norm's expression may use (F-20.1), computed by
# engine/policy.py from the aligned facts and the case.
POLICY_INPUTS = {
    # Latest audited financial statements.
    "revenue_from_operations", "other_income", "ebitda", "depreciation", "finance_costs", "profit_before_tax",
    "profit_after_tax", "share_capital", "reserves_and_surplus", "net_worth", "long_term_borrowings",
    "short_term_borrowings", "total_borrowings", "inventories", "trade_receivables", "trade_payables",
    "current_assets", "current_liabilities",
    # The case, the documents and the other stages.
    "amount_requested", "vintage_years", "bureau_rank", "market_value", "realisable_value",
    "annual_instalments", "proposed_instalments", "blocking_items_open", "audited_years",
}

# The only expression nodes a norm may use (F-20.1): arithmetic over inputs and numbers.
ALLOWED_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub,
                 ast.Constant, ast.Name, ast.Load)


def unsupported_nodes(tree: ast.AST) -> list[str]:
    """The node types in a parsed expression that a norm may not use."""
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED_NODES) or (
            isinstance(node, ast.Constant)
            and (isinstance(node.value, bool) or not isinstance(node.value, (int, float)))
        ):
            bad.append(type(node).__name__)
    return bad


class DeviationCategory(BaseModel):
    key: str
    label: str


class PolicyNorm(BaseModel):
    """One norm (F-20.1): an expression over POLICY_INPUTS, a threshold, the
    deviation category a breach falls under, and its source. A ratio norm
    takes its label, unit, direction and threshold from `ratios`."""

    id: str
    family: Literal["eligibility", "ratios", "security_cover", "documentation"]
    expression: str
    ratio: str | None = None
    label: str | None = None
    unit: Literal["x", "%", "days", "years", "inr", "count", "rank"] | None = None
    kind: Literal["min", "max"] | None = None
    threshold: float | None = None
    category: str
    applies_when: Literal["always", "working_capital", "turnover_method", "term_debt", "collateral"] = "always"
    """turnover_method: a working-capital request at or below working_capital.mpbf_above_limit_inr."""
    constitutions: list[Literal["private_limited", "proprietorship", "partnership"]] | None = None
    """When set, the norm does not apply to a case of another known constitution."""
    non_positive_denominator: Literal["cannot_evaluate", "deviation"] = "cannot_evaluate"
    """A divisor that is zero or negative: the norm cannot be evaluated, or is a deviation
    (leverage on a non-positive net worth is never a pass)."""
    pd_gap: Literal["ask", "skip"] = "ask"
    """skip: when the norm cannot be evaluated, the promoter is not asked (the bank obtains the input)."""
    source: Source | None = None
    status: Status | None = None
    note: str | None = None
    pd_question: str | None = None
    """Overrides the family's personal-discussion question for a deviation (F-24.1)."""
    pd_gap_question: str | None = None
    """Overrides `pd_questions.cannot_evaluate` when the norm cannot be evaluated for want of an input
    (F-24.1), with the same placeholders. A version published before it existed reads as None."""


class PolicySection(BaseModel):
    """config/policy.yaml"""

    working_capital: WorkingCapitalPolicy
    ratios: list[PolicyRatio]
    available_ratios: list[PolicyRatio] = Field(default_factory=list)
    deviation_categories: list[DeviationCategory] = Field(default_factory=list)
    norms: list[PolicyNorm] = Field(default_factory=list)
    lap: LapNormsConfig | None = None
    """The loan against property norms (L-25); a version published before it existed reads as None."""
    pd_questions: dict[str, str] = Field(default_factory=dict)
    """Per norm family, what to ask the promoter about a deviation, and per reason, about a norm that
    could not be evaluated (F-24.1); may use {label}, {subject} (the label as it reads inside a
    sentence), {actual}, {required}, {period}, {missing}, {inputs} and, for a norm that could not be
    evaluated, {reason} (the memo's sentence saying why)."""


def _authored_keys(model: type[BaseModel], data: object, info: ValidationInfo, where: str) -> None:
    """A key the model does not define, refused only when the files are validated for a publish (the
    writer passes the context `authored`): a misspelt rule would otherwise be dropped and the item would
    apply to every case. A version published earlier is read as it is."""
    if not (info.context or {}).get("authored") or not isinstance(data, dict):
        return
    unknown = sorted(set(data) - set(model.model_fields))
    if unknown:
        raise ValueError(f"{where}: unknown keys {unknown}")


class CoverageRule(BaseModel):
    """What "complete" means for an item beyond presence (F-13.2), always
    measured from the case's fixed as_of date (principle 8)."""

    kind: Literal["financial_year", "assessment_years", "monthly_periods", "account_months", "parties", "statements"]
    offset: int = 0
    """financial_year: 1 is the latest financial year ended before as_of, 2 the one before."""
    count: int = 0
    """assessment_years: how many, counting back from the latest."""
    months: int = 0
    """monthly_periods / account_months: complete calendar months before the as_of month."""
    audited_year: bool = False
    """monthly_periods / account_months: also every month of the latest audited financial year
    (April to March, the year financial_year offset 1 names), so the turnover the returns and the
    statements show can be compared with the audited accounts (the TO cross-checks)."""
    statements: list[str] = Field(default_factory=list)
    """statements (and financial_year): sections that must be present, e.g.
    balance_sheet, profit_and_loss."""
    named_in: list[str] = Field(default_factory=list)
    """parties: only the people a field of the intake form names (`<section>.<field>`, a `parties`
    field of a repeating section, e.g. properties.owners, whose names are joined by "; "). Empty means
    every person on the case."""
    what: str | None = None
    """parties: what each person's document is, as the gap names it ("signature proof": "Signature proof
    missing for 1 of 2: ..."). None names it KYC (PAN and address proof)."""

    @model_validator(mode="before")
    @classmethod
    def _known_keys(cls, data: object, info: ValidationInfo) -> object:
        _authored_keys(cls, data, info, "checklist_taxonomy coverage")
        return data


class ChecklistCondition(BaseModel):
    """When an item applies beyond its product, customer type and case type: ANY one part is enough
    (plan 2026-11-27 section 7.3). Each id is checked against config/app.yaml and the product's form in
    config/intake.yaml when the configuration is published."""

    model_config = ConfigDict(extra="forbid")

    case_types: list[str] = Field(default_factory=list)
    """The case's confirmed case type is one of these."""
    declared: list[str] = Field(default_factory=list)
    """The intake form declares a value for one of these single fields (an identifier such as gstin, or a
    declared figure): anything but empty, zero or "no"."""
    rows: list[str] = Field(default_factory=list)
    """The intake form has a row in one of these repeating sections (existing_loans)."""

    def is_empty(self) -> bool:
        return not (self.case_types or self.declared or self.rows)


class ChecklistItemDef(BaseModel):
    id: str
    name: str
    category: str
    constitutions: list[Literal["private_limited", "proprietorship", "partnership"]]
    """The constitutions whose cases it applies to, for a product whose customers are businesses
    (business banking). A product keyed by its own customer types (a loan against property) reads
    `customer_types` instead."""
    why: str
    basis: str
    source: Source
    blocking: bool
    weight: int
    products: list[str] = Field(default_factory=list)
    """The products (config/app.yaml) whose cases the item applies to. Empty means the default product
    only: a version published before products were named still loads, and gives no other product its
    business items."""
    customer_types: list[str] = Field(default_factory=list)
    """Only for cases of these customer types (config/app.yaml, the item's products' lists). Empty means
    every customer type; a case whose customer type is not yet known gets only such items."""
    case_types: list[str] = Field(default_factory=list)
    """Only for cases of these confirmed case types. Empty means every case type."""
    when_any: ChecklistCondition | None = None
    """Only when one of these holds of the case (a case type, a value declared, a repeating section
    with rows). None means always."""
    requires_attributes: list[str] = Field(default_factory=list)
    """Only applies when the case sets all of these attributes true
    (e.g. `collateral_present`). Empty means it always applies to its listed
    constitutions."""
    coverage: CoverageRule | None = None
    """Completeness rule; None means one valid document suffices."""
    request: str | None = None
    """How to ask for it when missing, in plain language (F-14.2)."""

    @model_validator(mode="before")
    @classmethod
    def _known_keys(cls, data: object, info: ValidationInfo) -> object:
        where = f"checklist_taxonomy.{data.get('id')}" if isinstance(data, dict) else "checklist_taxonomy item"
        _authored_keys(cls, data, info, where)
        return data


LapScope = Literal["case", "applicant", "property", "owner"]

# What an item's `applies_to` may test, by its scope: a case item tests the case alone; an applicant
# item the applicant's row and the case; a property item the property's row and the case.
LAP_APPLIES_TO_KEYS: dict[str, set[str]] = {
    "case": {"case_types"},
    "applicant": {"case_types", "profiles", "roles", "other_income", "has"},
    "property": {"case_types", "property_types", "has"},
    "owner": {"case_types"},
}
LAP_PLACEHOLDERS: dict[str, set[str]] = {"case": set(), "applicant": {"applicant"}, "property": {"property"},
                                    "owner": {"owner", "property"}}
# Coverage rules that read only the documents given to them, so they work on one applicant's documents.
LAP_COVERAGE_KINDS = {"financial_year", "assessment_years", "monthly_periods", "account_months", "statements"}


class LapStage(BaseModel):
    """A bank stage a loan against property document is needed by (L-06.4)."""

    id: str
    label: str


class LapPendingType(BaseModel):
    """A document type the checklist names that the document types do not hold yet. Its items are
    satisfied once the type is published and documents are recognised as it (L-07)."""

    id: str
    name: str


class LapAppliesTo(BaseModel):
    """When an item applies (L-06.1, L-06.2). Every key given must match; a key left out matches
    everything. Values are ids of config/lap_intake.yaml's option lists."""

    model_config = ConfigDict(extra="forbid")

    case_types: list[str] | None = None
    profiles: list[str] | None = None
    roles: list[str] | None = None
    other_income: list[str] | None = None
    """Any one of these declared on the applicant's row."""
    property_types: list[str] | None = None
    has: list[str] | None = None
    """Fields of the row that must be given (for example gstin)."""

    def keys(self) -> list[str]:
        return [k for k in type(self).model_fields if getattr(self, k) is not None]


class LapItemDef(BaseModel):
    """A loan against property checklist item (L-06.2), repeated per applicant or per property by
    its scope (L-06.3)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    section: str
    scope: LapScope
    applies_to: LapAppliesTo = Field(default_factory=LapAppliesTo)
    stage: str
    satisfied_by: list[str] = Field(min_length=1)
    """Document type ids; any one of them satisfies the item (L-06.6)."""
    coverage: CoverageRule | None = None
    """Completeness rule over the instance's own documents; None means one valid document suffices."""
    blocking: bool
    weight: int = Field(gt=0)
    why: str
    basis: str
    request: str
    """How to ask for it; {applicant} or {property} name whom it is for."""
    source: Source

    @model_validator(mode="after")
    def _scope(self) -> "LapItemDef":
        wrong = sorted(set(self.applies_to.keys()) - LAP_APPLIES_TO_KEYS[self.scope])
        if wrong:
            raise ValueError(f"{self.id}: a {self.scope} item cannot test {', '.join(wrong)}")
        names = {f for _, f, _, _ in string.Formatter().parse(self.request) if f is not None}
        if names - LAP_PLACEHOLDERS[self.scope]:
            raise ValueError(f"{self.id}: request may name only {sorted(LAP_PLACEHOLDERS[self.scope]) or 'nothing'}")
        if self.coverage is not None and self.coverage.kind not in LAP_COVERAGE_KINDS:
            raise ValueError(f"{self.id}: coverage {self.coverage.kind!r} needs the case's parties, "
                             "not one applicant's")
        return self


class LapChecklist(BaseModel):
    """The loan against property checklist (docs/lap-functional-requirements.md L-06), derived after a
    case is created from its applicants, properties and case type (engine/lap/checklist.py)."""

    review_gate_threshold: int
    review_gate_stages: list[str] = Field(min_length=1)
    """The stages the review gate counts (L-06.4); later stages are listed and do not block."""
    stages: list[LapStage] = Field(min_length=1)
    sections: list[str]
    """Order of the items within each applicant, property and the case."""
    pending_document_types: list[LapPendingType] = Field(default_factory=list)
    items: list[LapItemDef]


class ChecklistTaxonomySection(BaseModel):
    """config/checklist_taxonomy.yaml"""

    sections: list[str]
    section_weight: dict[str, int]
    review_gate_threshold: int
    disbursement_gate_threshold: int
    items: list[ChecklistItemDef]
    lap: LapChecklist | None = None
    """Loan against property: its own checklist. A version published before it existed has none."""


def lap_checklist_problems(lap: LapChecklist, type_ids: set[str], bbg_item_ids: set[str]) -> list[str]:
    """What is wrong with the loan against property checklist, one problem per line."""
    where = "checklist_taxonomy.lap"
    problems: list[str] = []
    stage_ids = [s.id for s in lap.stages]
    pending = [p.id for p in lap.pending_document_types]
    item_ids = [i.id for i in lap.items]
    for label, ids in (("stage", stage_ids), ("pending document type", pending), ("item", item_ids),
                       ("section", lap.sections)):
        problems += [f"{where}: {label} {i!r} listed twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    problems += [f"{where}: review_gate_stages names unknown stage {s!r}" for s in lap.review_gate_stages
                 if s not in stage_ids]
    problems += [f"{where}.pending_document_types: {p!r} is a published document type; remove it here"
                 for p in pending if p in type_ids]
    problems += [f"{where}.items: {i!r} is also a business-banking item id" for i in item_ids if i in bbg_item_ids]
    known = type_ids | set(pending)
    for item in lap.items:
        at = f"{where}.items.{item.id}"
        if item.stage not in stage_ids:
            problems.append(f"{at}: unknown stage {item.stage!r}")
        if item.section not in lap.sections:
            problems.append(f"{at}: section {item.section!r} is not in lap.sections")
        problems += [f"{at}: satisfied_by unknown document type {t!r}" for t in item.satisfied_by if t not in known]
    return problems


DocumentGroup = Literal[
    "origination",
    "constitution",
    "registration",
    "kyc",
    "financials",
    "tax",
    "banking",
    "working_capital",
    "collateral",
    "bureau",
    "other_known",
]

InstanceKey = Literal["none", "period", "year", "account", "person", "property"]


class PartyList(BaseModel):
    """A list of people a document names (F-10.2): the field that holds them and, for a list of
    objects, the key of each part. A plain list of names has no `name_key`."""

    field: str
    name_key: str | None = None
    din_key: str | None = None
    pan_key: str | None = None
    designation_key: str | None = None
    din_field: str | None = None
    """For a plain list of names: a parallel list of DINs, used only when it has one per name."""
    role: str | None = None
    """The party's role when the document does not say (director, partner, proprietor)."""


class DocumentTypeDef(BaseModel):
    id: str
    name: str
    group: DocumentGroup
    description: str
    """What the document is, in one sentence; also the model's description."""
    satisfies: list[str] = Field(default_factory=list)
    """Checklist item ids this type can satisfy (F-09.6). Empty for types
    that satisfy nothing (origination and other known types)."""
    instance_key: InstanceKey = "none"
    personal: bool = False
    """Belongs to a person and is attributed to a party (F-10)."""
    partner_output: bool = False
    """A report from RBL's GST, bank-statement analysis or bureau partner (F-11)."""
    provenance: Literal["declared", "borrower_supplied", "independent"] | None = None
    """Where the document comes from, as the cross-verification board tags it: declared (the
    RM's message, the borrower's declaration), borrower-supplied (uploaded financials, returns,
    statements) or independent (bureau, partner GST and bank-statement analysis reports).
    Required when publishing (cross_check); a version published before it existed reads as None."""
    party_list: PartyList | None = None
    """People this document names, for the case's party set (F-10.2)."""


class DocumentTypesSection(BaseModel):
    """config/document_types.yaml (F-00.4)."""

    types: list[DocumentTypeDef]
    """The closed list. Signals, fields and tables of each type are in the ingestion sections
    (config/ingestion/), published in the same version (FRD AD-2a)."""


USER_TYPE_FIELD = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
USER_TYPE_MAX_FIELDS = 20


class UserDocumentTypeField(BaseModel):
    name: str
    """Dictionary name (lower case, underscores), as a case document type's (F-09.8)."""
    hint: str | None = None


class UserDocumentTypeDef(BaseModel):
    """A document type saved for every appraisal of one product when a person makes one on the Files page (F-09.11).
    Never offered to the classifier: a person assigns it to a document the classifier could not identify. It names
    no person: who made it is in the decision log. A version published with `saved_by` and `saved_by_name` still
    reads (keys the model does not define are ignored)."""

    id: str
    product: str
    """An app.yaml product id (bbg, lap): the type is offered on that product's appraisals only."""
    name: str
    description: str | None = None
    made_from_file: str | None = None
    """The name of the file the type was first made from (the last part of a path inside an archive). Empty when it
    was made without a document, and in a version saved before the name was kept. Kept in the published version
    only, never written to config/user_document_types.yaml (`writer.write_user_types_file`)."""
    fields: list[UserDocumentTypeField] = Field(default_factory=list)
    """Empty: the model proposes the fields, as for a case document type (F-15.8)."""
    saved_at: str


class UserDocumentTypesSection(BaseModel):
    """config/user_document_types.yaml (F-09.11): saved automatically when a document type is made on the Files
    page, as a new published version, and the file rewritten to match. The document service never reads it (it
    loads only the `ingestion.*` sections)."""

    types: list[UserDocumentTypeDef] = Field(default_factory=list)

    def problems(self) -> list[str]:
        out: list[str] = []
        ids = [t.id for t in self.types]
        if len(ids) != len(set(ids)):
            out.append("user_document_types: duplicate type ids")
        seen: set[tuple[str, str]] = set()
        for t in self.types:
            key = (t.product, " ".join(t.name.split()).casefold())
            if key in seen:
                out.append(f"user_document_types.{t.id}: {t.name!r} is saved twice for {t.product}")
            seen.add(key)
            names = [f.name for f in t.fields]
            if len(names) != len(set(names)):
                out.append(f"user_document_types.{t.id}: a field is named twice")
            if len(names) > USER_TYPE_MAX_FIELDS:
                out.append(f"user_document_types.{t.id}: at most {USER_TYPE_MAX_FIELDS} fields")
            out += [f"user_document_types.{t.id}: {n!r} is not a usable field name"
                    for n in names if not USER_TYPE_FIELD.match(n)]
        return out


class DocumentAge(BaseModel):
    type_id: str
    max_age_days: int
    measured_from: Literal["document_date", "period_end", "as_at_date", "valuation_date"]
    source: Source


class DocumentValidity(BaseModel):
    """A date printed on a document that must hold at the case's as_of date.

    expires: the date is the last day the document is valid (ID expiry, validity end);
    a date before as_of makes it expired. not_future: the date is when the document was
    made; a date after as_of is suspect. An absent date is no finding.
    """

    type_id: str
    field: str
    kind: Literal["expires", "not_future"]
    source: Source


class DocumentAgesSection(BaseModel):
    """config/document_ages.yaml (F-13.2)."""

    ages: list[DocumentAge]
    validity: list[DocumentValidity] = []


class Tolerance(BaseModel):
    key: str
    label: str
    # New fields (docs/cross-verification-schema.md §2.5). Use whichever applies:
    # percent for amount comparisons, ratio for similarity/count, days for date gaps.
    # amount and pass_when are reserved for when RBL supplies absolute floors.
    percent: float | None = None
    ratio: float | None = None
    days: int | None = None
    amount: int | None = None
    pass_when: Literal["either", "both"] | None = None
    source: Source
    # Derived for backward compat — existing code reads t.value and t.unit.
    value: float = 0.0
    unit: Literal["%", "inr", "days", "ratio"] = "%"

    @model_validator(mode="before")
    @classmethod
    def _derive_legacy(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        if "value" not in data:
            if data.get("percent") is not None:
                data["value"] = float(data["percent"])
                data.setdefault("unit", "%")
            elif data.get("ratio") is not None:
                data["value"] = float(data["ratio"])
                data.setdefault("unit", "ratio")
            elif data.get("days") is not None:
                data["value"] = float(data["days"])
                data.setdefault("unit", "days")
        return data

    def passes(self, *, gap: float, larger: float) -> bool:
        """True when the gap is within tolerance.

        gap: absolute difference between the two amounts (always ≥ 0).
        larger: the larger of the two amounts (used for percent calculation).
        """
        pct_ok = True
        abs_ok = True
        if self.percent is not None:
            pct_ok = (gap / larger * 100 <= self.percent) if larger else (gap == 0)
        if self.amount is not None:
            abs_ok = gap <= self.amount
        if self.pass_when == "either":
            return pct_ok or abs_ok
        return pct_ok and abs_ok

    def description(self, *, gap: float, larger: float) -> str:
        """Human-readable description of this tolerance and whether the gap passes."""
        parts = []
        if self.percent is not None:
            parts.append(f"{self.percent:.4g}%")
        if self.amount is not None:
            parts.append(f"₹{self.amount:,.0f}")
        tol_str = (" or " if self.pass_when == "either" else " and ").join(parts)
        pct_gap = (gap / larger * 100) if larger else 0.0
        ok = self.passes(gap=gap, larger=larger)
        return f"{'within' if ok else 'exceeds'} {tol_str} (gap {pct_gap:.1f}%)"


class TolerancesSection(BaseModel):
    """config/tolerances.yaml (F-19)."""

    tolerances: list[Tolerance]


class CreditExclusion(BaseModel):
    """One bank-credit exclusion rule (F-18.2)."""

    id: str
    label: str
    categories: list[str]
    """The transaction categories (config/txn_classification.yaml) this rule removes from credits."""


class AlignmentSection(BaseModel):
    """config/alignment.yaml (F-18)."""

    financial_year_start_month: int = Field(ge=1, le=12)
    bank_credit_exclusions: list[CreditExclusion]
    name_noise_words: list[str]
    own_bank_names: list[str] = Field(default_factory=list)
    """The names a board resolution in favour of this bank may use (BR-03)."""
    overlapping_statements: Literal["latest_statement", "keep_all"] = "latest_statement"
    """Several statements of one account covering a month: read the month from the one ending latest, or
    from every one (their shared transactions then count twice)."""


TxnDirection = Literal["credit", "debit"]
TxnLookup = Literal["own_account_number", "borrower_name", "lender_name", "director_name"]


class TxnCategory(BaseModel):
    id: str
    direction: TxnDirection
    label: str


class TxnChannel(BaseModel):
    id: str
    pattern: str


class TxnCounterparty(BaseModel):
    strip: list[str]
    noise_words: list[str]
    lender_cues: list[str]


class TxnPairing(BaseModel):
    days: int = Field(ge=0)


class TxnModel(BaseModel):
    """The model pass over what the rules could not settle."""

    enabled: bool = True
    accept: list[Literal["high", "medium", "low"]]
    confidence: dict[Literal["high", "medium", "low"], float]
    max_narrations: int = Field(gt=0)
    withhold: list[str] = Field(default_factory=list)
    """Categories the model is never offered: only the case's own facts can decide them."""
    high_only: list[str] = Field(default_factory=list)
    """Categories the model's answer settles only at high confidence."""


class TxnRule(BaseModel):
    """One narration rule (config/txn_classification.yaml). It matches when the direction agrees, some
    `any` pattern is found (or none is asked for), no `none` pattern is found, and, when `lookup`
    names something the case supplies, the narration mentions it."""

    id: str
    category: str
    tier: int = Field(ge=1, le=3)
    direction: TxnDirection
    any: list[str] = Field(default_factory=list)
    none: list[str] = Field(default_factory=list)
    lookup: TxnLookup | None = None
    counterparty: str = "none"
    """`none`, `auto` (what is left after the strip patterns), or a pattern with a capture group: with several
    alternatives (the party before the cue or after it), the first group that matched is the party."""
    confidence: float = Field(gt=0, le=1)


class TxnClassificationSection(BaseModel):
    """config/txn_classification.yaml: the deterministic pass over bank-statement transactions."""

    categories: list[TxnCategory]
    channels: list[TxnChannel]
    counterparty: TxnCounterparty
    recurring_mandate_channels: list[str] = Field(default_factory=list)
    round_amount_multiple: int = Field(gt=0)
    pairing: TxnPairing
    model_threshold: float = Field(ge=0, le=1)
    model: TxnModel
    rules: list[TxnRule]

    def problems(self) -> list[str]:
        out: list[str] = []
        cats = {c.id: c for c in self.categories}
        if len(cats) != len(self.categories):
            out.append("txn_classification: duplicate category ids")
        for fallback in ("other_credit", "other_debit"):
            if fallback not in cats:
                out.append(f"txn_classification: needs the category {fallback!r}")
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            out.append("txn_classification: duplicate rule ids")
        for name, listed in (("withhold", self.model.withhold), ("high_only", self.model.high_only)):
            out += [f"txn_classification.model.{name}: unknown category {c!r}" for c in listed if c not in cats]
        if set(self.model.confidence) != {"high", "medium", "low"}:
            out.append("txn_classification.model: needs a confidence for high, medium and low")

        def compiles(where: str, pattern: str, groups: int | None = None) -> None:
            try:
                rx = re.compile(pattern, re.I)
            except re.error as e:
                out.append(f"{where}: bad pattern {pattern!r} ({e})")
                return
            if groups is not None and rx.groups < groups:
                out.append(f"{where}: pattern {pattern!r} needs at least {groups} capture group(s)")

        for ch in self.channels:
            compiles(f"txn_classification.channels.{ch.id}", ch.pattern)
        for p in self.counterparty.strip:
            compiles("txn_classification.counterparty.strip", p)
        for r in self.rules:
            where = f"txn_classification.rules.{r.id}"
            cat = cats.get(r.category)
            if cat is None:
                out.append(f"{where}: unknown category {r.category!r}")
            elif cat.direction != r.direction:
                out.append(f"{where}: a {r.direction} rule cannot give the {cat.direction} category {r.category!r}")
            if not r.any and not r.lookup:
                out.append(f"{where}: needs `any` patterns or a `lookup`")
            for p in [*r.any, *r.none]:
                compiles(where, p)
            if r.counterparty not in ("none", "auto"):
                compiles(f"{where}.counterparty", r.counterparty, groups=1)
        return out


class BankConductSection(BaseModel):
    """config/bank_conduct.yaml: thresholds for reading the conduct of the bank accounts."""

    class Cash(BaseModel):
        share_flag_pct: float = Field(ge=0)
        large_deposit: float = Field(ge=0)

    class Returns(BaseModel):
        flag_per_month: int = Field(ge=1)

    class Concentration(BaseModel):
        top1_flag_pct: float = Field(ge=0)
        top5_flag_pct: float = Field(ge=0)
        min_parties: int = Field(ge=1)

    class RoundTrip(BaseModel):
        window_days: int = Field(ge=0)
        amount_match_pct: float = Field(ge=0)
        min_amount: float = Field(ge=0)

    class Balance(BaseModel):
        spike_ratio: float = Field(gt=1)
        drop_pct: float = Field(ge=0, le=100)
        drop_days: int = Field(ge=1)

    class Promoter(BaseModel):
        drawings_flag_pct: float = Field(ge=0)

    class Unusual(BaseModel):
        multiple_of_median: float = Field(gt=1)
        min_amount: float = Field(ge=0)
        weekend_min_amount: float = Field(ge=0)

    class Integrity(BaseModel):
        balance_tolerance: float = Field(ge=0)

    cash: Cash
    returns: Returns
    concentration: Concentration
    round_trip: RoundTrip
    balance: Balance
    statutory_due_day: dict[str, int]
    promoter: Promoter
    unusual: Unusual
    integrity: Integrity


CrossCheckVariable = Literal[
    "entity_pan",
    "gstin",
    "legal_name",
    "cin",
    "promoter_set",
    "director_identifiers",
    "incorporation_particulars",
    "memorandum_directors",
    "person_names",
    "borrowing_limit",
    "signatories_are_directors",
    "resolution_lender",
    "resolution_date",
    "turnover_audited_vs_gst",
    "turnover_gst_vs_bank",
    "turnover_audited_vs_bank",
    "turnover_declared_vs_evidenced",
    "turnover_itr_vs_audited",
    "turnover_itr_vs_gst",
    "turnover_itr_vs_bank",
    "turnover_gst_vs_bank_window",
    "itr_years",
    "itr_profit",
    "comparatives",
    "year_end_balance",
    "declared_accounts_with_statements",
    "evidenced_accounts_declared",
    "facilities_reconcile",
    "emis_to_declared_lenders",
    "borrowings_serviced",
    # Loan against property (engine/lap/crosschecks/): each applicant's and each property's own checks.
    "lap_applicant_pan",
    "lap_applicant_name",
    "lap_applicant_aadhaar",
    "lap_files_named_others",
    "lap_itr_income",
    "lap_bank_holders",
    "lap_salary_vs_bank",
    "lap_bureau_obligations",
    "lap_deed_owners",
    "lap_property_address",
    "lap_applicant_dob",
    "lap_residence_pin",
    "lap_form16_vs_slips",
    "lap_employer_name",
    "lap_itr_turnover_vs_bank",
    "lap_rent_vs_credits",
    "lap_bureau_vs_bank_emis",
    "lap_bt_outstanding",
    "lap_property_owner_names",
    "lap_gst_turnover",
    "lap_valuation_variance",
    "lap_property_on_other_case",
    "lap_charges",
    "lap_field_visit",
]

# Where a rule's outcome is shown and reported (the Cross-verification tab, the CAM).
CheckArea = Literal["identity", "authority", "turnover", "tax", "financials", "accounts", "obligations", "income",
                    "property"]


class CrossCheckRule(BaseModel):
    """One cross-check (F-19.1)."""

    id: str
    title: str
    """What the rule compares, in words ("Audited turnover against GST outward supplies")."""
    finding_title: str | None = None
    """The finding in plain English when the rule fails ("Audited turnover not supported by bank credits").
    Required when publishing (cross_check); a version published before it existed reads as None."""
    policy_ref: str | None = None
    """The credit policy clause the rule enforces, when RBL supplies one."""
    area: CheckArea
    variable: CrossCheckVariable
    sources: list[str]
    comparison: Literal["exact", "tolerance", "set_equal", "set_contains", "presence", "bound", "order"]
    """F-19.1's five comparisons, plus `bound` (one value at least or at most
    another) and `order` (dates in sequence)."""
    tolerance: str | None = None
    severity: Literal["serious", "moderate", "mild"]
    blocking: bool
    """Blocks submission: the memo cannot be drafted while a failure is not accepted or dismissed."""
    case_field: Literal["pan", "gstin", "cin", "udyam"] | None = None
    """The case header identifier the value every document agrees on can be recorded onto."""
    explanation: str
    query: str | None = None
    pd_question: str | None = None
    """What to ask the promoter in the personal discussion when the rule
    fails (F-24.1); may use {explanation}."""
    enabled: bool = True
    """A switched-off rule stays in configuration, and is still validated, but is not run: it gives
    no finding, so no review item, query, CAM or PD-note entry, and blocks nothing. A version
    published before the switch existed reads every rule as enabled."""
    products: list[str] | None = None
    """The products (config/app.yaml `products`) the rule runs for; None runs it for every product. A
    rule that does not run for a case's product gives it no finding, review item, query, CAM or
    PD-note entry. A version published before it existed reads every rule as running for every product."""


class CrossChecksSection(BaseModel):
    """config/crosschecks.yaml (F-19)."""

    rules: list[CrossCheckRule]
    lap_rules: list[CrossCheckRule] = Field(default_factory=list)
    """Loan against property's own checks (engine/lap/crosschecks/), apart from business banking's `rules`
    so that list reads as it always did; rules_for('lap') returns them."""
    pd_incomplete: str = "{title}: {explanation}"
    """The personal-discussion question for a check left incomplete (F-24.1); may use {title},
    {explanation} and {request} (what would complete the check)."""
    pd_finding: str = "{explanation} What is the position, and what will be provided?"
    """The personal-discussion question for a failed finding, not found not valid, whose rule has no
    `pd_question` of its own (F-24.1); may use {explanation}. A version published before it existed
    reads this default."""

    @property
    def enabled_rules(self) -> list[CrossCheckRule]:
        """The rules that run, in their configured order."""
        return [r for r in self.rules if r.enabled]

    def rules_for(self, product: str | None) -> list[CrossCheckRule]:
        """The enabled rules that run for a case of this product, in their configured order. A case
        with no product is one made before products existed: business banking's, so it runs business
        banking's rules (those for every product and those naming bbg), never another product's."""
        product = product or "bbg"
        every = [*self.enabled_rules, *(r for r in self.lap_rules if r.enabled)]
        return [r for r in every if r.products is None or product in r.products]


CamKind = Literal[
    "snapshot", "borrower_profile", "proposal", "promoters", "financial_performance", "working_capital",
    "turnover", "banking", "existing_facilities", "cross_verification", "policy", "documentation",
]


class CamPartDef(BaseModel):
    """One part of a memo section: what it is drafted from, under its own subheading."""

    id: str
    kind: CamKind
    title: str


class CamSectionDef(BaseModel):
    """A memo section: drafted from one kind (`kind`, a version published before parts existed), or
    from several parts in order, each under its subheading."""

    id: str
    kind: CamKind | None = None
    title: str
    purpose: str | None = None
    """One line under the section's title on the screen: what the section is for."""
    parts: list[CamPartDef] = Field(default_factory=list)

    def drafted_from(self) -> list[CamPartDef]:
        if self.parts:
            return self.parts
        return [CamPartDef(id=self.id, kind=self.kind, title=self.title)] if self.kind else []


class ModelRetry(BaseModel):
    """How a failed model call is retried, by the kind of failure (engine/model_retry.py)."""

    server_attempts: int = Field(3, ge=1)            # total attempts for server_unavailable / timeout
    server_backoff_s: list[float] = Field(default_factory=lambda: [2.0, 4.0], min_length=1)
    backoff_jitter: float = Field(0.2, ge=0, lt=1)
    rate_limit_attempts: int = Field(3, ge=1)
    rate_limit_wait_s: float = Field(60, gt=0)
    max_wait_s: float = Field(90, gt=0)
    breaker_failures: int = Field(5, ge=1)
    breaker_cooldown_s: float = Field(120, gt=0)


class CamCopilotConfig(BaseModel):
    """The model that redrafts a memo section in other words (Regenerate with copilot). Only the
    sampling parameters named here are sent; every answer is recorded and replayed for the same
    request, so a section reads the same each time it is shown."""

    enabled: bool = False
    provider: Literal["openai", "azure"] = "openai"
    model: str = ""
    """The model id: the call log, the prices and the names on Model usage use it."""
    deployment: str | None = None
    """Azure only: the deployment's name, sent as the request's `model` (base_url is then <endpoint>/openai/v1)."""
    base_url: str = "https://api.openai.com/v1"
    api_key_env: str = "OPENAI_API_KEY"
    temperature: float | None = None
    seed: int | None = None
    timeout_s: int = 60
    max_retries: int | None = None
    """Read from a version published with it before `retry` (server_attempts = max_retries + 1)."""
    retry: ModelRetry | None = None
    """None in a version published before it: the defaults then apply."""
    system: str = ""
    user: str = ""

    @model_validator(mode="after")
    def _retry(self) -> "CamCopilotConfig":
        if self.provider == "azure" and not self.deployment:
            raise ValueError("copilot provider azure needs `deployment`: the name the model was deployed under")
        if self.retry is None:
            self.retry = ModelRetry(**({"server_attempts": self.max_retries + 1} if self.max_retries is not None else {}))
        return self


PdTopicArea = Literal["identity", "income", "property", "turnover", "accounts", "obligations", "policy"]


class PdNoteConfig(BaseModel):
    """The PD question note's wording (F-24): its title, the blank lines for the record of the
    discussion, the title of each topic the questions are asked under, the sign-off and the labels in
    the downloaded note."""

    title: str = "Personal discussion — question note"
    record_fields: list[str] = Field(default_factory=list)
    topics: dict[PdTopicArea, str] = Field(default_factory=lambda: {
        "identity": "Identity and KYC", "income": "Income", "property": "Property",
        "turnover": "Turnover, tax and sales", "accounts": "Bank accounts", "obligations": "Existing borrowings",
        "policy": "Policy norms"})
    """Each topic's title, by area. The note asks the topics in the order of PdTopicArea: a published
    version keeps no order of keys."""
    sign_off: list[str] = Field(default_factory=lambda: ["Discussion held by"])
    """The sign-off block's roles, in order."""
    labels: dict[str, str] = Field(default_factory=dict)
    """The headings and labels inside the downloaded note, by key (people_to_meet, why_we_ask, …); a
    key not given keeps the download's own wording."""


LapCamKind = Literal[
    "lap_glance", "lap_applicants", "lap_business", "lap_bureau", "lap_banking", "lap_income", "lap_obligations",
    "lap_property", "lap_valuation", "lap_eligibility", "lap_cross_verification", "lap_policy", "lap_verification",
    "lap_documentation", "lap_conditions",
]
"""What a loan against property memo's part is drafted from (docs/lap-functional-requirements.md L-29)."""


class LapCamPartDef(BaseModel):
    id: str
    kind: LapCamKind
    title: str


class LapCamSectionDef(BaseModel):
    """A loan against property memo section: drafted from its parts in order, or (no parts) left for the analyst."""

    id: str
    title: str
    purpose: str | None = None
    parts: list[LapCamPartDef] = Field(default_factory=list)

    def drafted_from(self) -> list[LapCamPartDef]:
        return self.parts


class LapCamLayout(BaseModel):
    """config/cam.yaml `lap`: the loan against property memo's own layout (L-29.1). The risks close the memo as
    business banking's summary does, then the recommendation and the sign-off."""

    title: str
    product_label: str = "Loan against property"
    template_note: str | None = None
    interim_template: bool = True
    sections: list[LapCamSectionDef] = Field(min_length=1)
    summary_title: str
    summary_purpose: str | None = None
    recommendation_title: str
    recommendation_purpose: str | None = None
    recommendation_prompts: list[str] = Field(default_factory=list)
    sign_off: list[str] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)
    """Labels of the memo's header lines and the downloads, by key; a key not given keeps the engine's wording."""

    @model_validator(mode="after")
    def _unique(self) -> "LapCamLayout":
        sections = [s.id for s in self.sections]
        parts = [p.id for s in self.sections for p in s.parts]
        kinds = [p.kind for s in self.sections for p in s.parts]
        for what, seen in (("section id", sections), ("part id", parts), ("kind", kinds)):
            twice = sorted({x for x in seen if seen.count(x) > 1})
            if twice:
                raise ValueError(f"cam.yaml lap: each {what} is used once; twice: {', '.join(twice)}")
        return self


class CamSectionConfig(BaseModel):
    """config/cam.yaml (F-23.1, F-24). A version published before the title, the template note, the
    recommendation prompts, the sign-off, the labels and the PD note's wording existed reads them as
    these defaults."""

    interim_template: bool
    title: str = "Credit Approval Memo"
    template_note: str | None = None
    """Said on the memo while its layout is assumed."""
    sections: list[CamSectionDef]
    summary_title: str
    summary_purpose: str | None = None
    recommendation_title: str
    recommendation_purpose: str | None = None
    rating_note: str | None = None
    """Said where a rating would be, while no rating model is configured."""
    copilot: CamCopilotConfig = Field(default_factory=CamCopilotConfig)
    recommendation_prompts: list[str] = Field(default_factory=list)
    """The headings credit completes under the recommendation, each left blank."""
    sign_off: list[str] = Field(default_factory=list)
    """The sign-off block's roles, in order."""
    labels: dict[str, str] = Field(default_factory=dict)
    """The headings and labels inside the downloaded memo, by key (case_id, sources, summary_findings,
    …); a key not given keeps the download's own wording."""
    pd_note: PdNoteConfig = Field(default_factory=PdNoteConfig)
    lap: LapCamLayout | None = None
    """The loan against property memo (L-29); None in a version published before it."""


class StatementLine(BaseModel):
    """A row of a statement table, found by its printed label (Epic 5c of the classification restructure).

    The label is matched by its wordings after its numbering ("(a)", "1.", "II.", "A.", "i)") is removed and case,
    punctuation and hyphens are folded: a label that is a wording wins over one that begins with it, which wins over
    one that holds it. With a `section`, only a row in that section of the table counts, where the table prints its
    section headings (statements.yaml sections)."""

    table: str
    wordings: list[str] = Field(default_factory=list)
    """How the line is printed ("Share capital", "Equity share capital")."""
    row: str | None = None
    """A regular expression for the label instead of wordings (kept for configurations published before wordings)."""
    section: str | None = None
    """The section of the table the line belongs to (current_liabilities): "Borrowings" under non-current liabilities
    is not the "Borrowings" under current liabilities."""
    group: str | None = None
    """The top-level group of the table the line belongs to (assets): the "TOTAL" printed under the assets is total
    assets, the one under equity and liabilities is not."""
    column: str | None = None
    """Overrides the section's column (for example `previous_period`)."""
    label: str = "particulars"
    """The column that holds the row's printed label."""
    excluding: list[str] = Field(default_factory=list)
    """Wordings a label must not hold to be the line: "Profit before extraordinary items and tax" holds "extraordinary
    items" but is not the line. Matched like the wordings, after numbering, case and punctuation are folded."""

    @model_validator(mode="after")
    def _one(self):
        if bool(self.wordings) == bool(self.row):
            raise ValueError("a statement line gives its wordings or a row pattern, not both and not neither")
        return self


class StatementSection(BaseModel):
    """A section of a statement table: the headings that open it and the label of its printed total."""

    headings: list[str]
    total: list[str] = Field(default_factory=list)
    """The printed total of the section ("Total current liabilities"), which its mapped lines must add up to."""


class GstLine(BaseModel):
    table: str
    wordings: list[str] = Field(default_factory=list)
    row: str | None = None
    column: str
    label: str = "description"


class AnalysisRatio(BaseModel):
    """A ratio the spread works out for every year from the statement lines, with no policy norm behind it
    (the bank's spread template): its row shows the figure and its working, and nothing is assessed against it."""

    key: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    label: str
    unit: Literal["x", "%", "days"]
    expression: str
    """Over statement lines and derived lines; + - * / and numbers."""
    formula: str
    """The working, in words, shown beside the ratio."""

    @model_validator(mode="after")
    def _parses(self):
        try:
            tree = ast.parse(self.expression, mode="eval")
        except SyntaxError as exc:
            raise ValueError(f"analysis ratio {self.key}: the expression does not parse: {exc.msg}") from exc
        allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.USub, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Name,
                   ast.Load, ast.Constant)
        bad = [type(n).__name__ for n in ast.walk(tree) if not isinstance(n, allowed)]
        if bad:
            raise ValueError(f"analysis ratio {self.key}: only lines, numbers and + - * / are allowed, not {bad[0]}")
        return self

    def names(self) -> list[str]:
        return [n.id for n in ast.walk(ast.parse(self.expression, mode="eval")) if isinstance(n, ast.Name)]


class StatementsSection(BaseModel):
    """config/statements.yaml: where the canonical financial lines are printed (F-18, F-20, F-22).

    The document-processing service returns each statement as a table of printed rows. The
    engine reads lines from those rows by label, and derives the rest, so the policy ratios, the
    spread and the turnover facts all use the same figures."""

    column: str = "current_period"
    """The column holding the statement's own year; the other column is the comparative."""
    lines: dict[str, StatementLine]
    derived: dict[str, str] = Field(default_factory=dict)
    """Line key to an expression over other lines (summed from the lines it names)."""
    display_unit: DisplayUnit = DEFAULT_UNIT
    """The unit financial figures are written in on the screens, the memo and the exports. A version
    published before this setting existed reads as crore, the unit the statement tables were headed in."""
    absent_is_nil: list[str] = Field(default_factory=list)
    """Lines a statement may leave out when it has nothing to report (inventories on a services company's
    balance sheet). Where the statement's table was read and the row is not on it, the line is 0 and marked
    not printed; a line not listed here stays missing and blocks whatever is derived from it."""
    gst_outward: GstLine
    """GST turnover: every row of the return's table that matches is summed."""
    itr_lines: dict[str, StatementLine | list[StatementLine]] = Field(default_factory=dict)
    """Lines of an income tax return, compared with the books and the other sources (TX-02 to TX-05): from its
    computation, and from the balance sheet and profit and loss account the forms for businesses print. A list names
    the places a line may be printed, in order: the first the return prints is the one used. A line `derived` names
    whose parts the return prints is derived the same way, when the return does not print it."""
    groups: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    """Per statement table, its top-level groups (equity and liabilities, assets) and the headings that open each."""
    sections: dict[str, dict[str, StatementSection]] = Field(default_factory=dict)
    """Per statement table, its sections in printed order (equity, non-current liabilities, ...), each with the
    headings that open it and its printed total."""
    grand_totals: dict[str, list[str]] = Field(default_factory=dict)
    """A printed total line and the sections whose mapped lines must add up to it (total assets: the asset sections)."""
    tie_out_rounding: float = Field(default=0.5, ge=0)
    """A section's mapped lines agree with its printed total within this many units of print per line summed."""
    spread_basis: dict[str, Literal["audited", "provisional", "projected"]] = Field(
        default_factory=lambda: {"audited_financial_statements": "audited"})
    """Document type to the spread column it fills (F-22). A version published before this setting existed
    reads as audited statements only, which is what the spread filled then."""
    analysis: list[AnalysisRatio] = Field(default_factory=list)
    """Ratios the spread shows each year with no norm behind them (the bank's spread template). A version published
    before this setting existed shows none."""

    @model_validator(mode="after")
    def _analysis_names_known_lines(self):
        known = set(self.lines) | set(self.derived)
        keys = [r.key for r in self.analysis]
        if len(keys) != len(set(keys)):
            raise ValueError("statements.analysis: each ratio needs a key of its own")
        for ratio in self.analysis:
            unknown = [n for n in ratio.names() if n not in known]
            if unknown:
                raise ValueError(f"analysis ratio {ratio.key} names {', '.join(unknown)}, which is not a statement line")
        return self


class MatrixAuthority(BaseModel):
    """An approving authority: a role or committee, never a person (F-21)."""

    key: str
    level: int = Field(ge=1)
    label: str
    status: Status


class ProductGroup(BaseModel):
    key: str
    label: str
    facilities: list[str] = Field(default_factory=list)
    """The facilities (config/app.yaml) this product takes; a product with a `case_product` takes none."""
    case_product: str | None = None
    """A product of its own (config/app.yaml `products`, e.g. lap) whose cases are matched by it and not by their
    facilities (a loan against property case has none); None for a product matched by its facilities."""

    @model_validator(mode="after")
    def _one_way_in(self) -> "ProductGroup":
        if bool(self.facilities) == bool(self.case_product):
            raise ValueError(f"product {self.key}: give its facilities, or the case product it is for, not both")
        return self


class AmountBand(BaseModel):
    up_to_inr: int | None = Field(default=None, gt=0)
    """Inclusive upper bound; None for the last, open band."""
    authority: str
    status: Status


class DeviationRule(BaseModel):
    category: str
    case_product: str | None = None
    """The product whose cases this rule is for; None for the products matched by their facilities (business
    banking). A product has a rule for each of its own deviation categories."""
    levels_above: int = Field(default=1, ge=0)
    at_least: str | None = None
    status: Status


class ApprovalMatrixSection(BaseModel):
    """config/approval_matrix.yaml (F-00.1, F-21): who must approve a case, by amount, product
    and the categories of its policy deviations."""

    source: Source
    status: Status
    note: str
    amount_basis: Literal["amount_requested"] = "amount_requested"
    authorities: list[MatrixAuthority] = Field(min_length=1)
    products: list[ProductGroup] = Field(min_length=1)
    bands: dict[str, list[AmountBand]]
    deviations: list[DeviationRule]


def matrix_problems(matrix: ApprovalMatrixSection, categories: set[str], facilities: set[str] | None = None,
                    product_categories: dict[str, set[str]] | None = None) -> list[str]:
    """What is wrong with an approval matrix, one problem per line. `categories`: the deviation categories of
    the products matched by their facilities; `product_categories`: those of each product of its own, by its id
    (config/app.yaml `products`): each has exactly one rule per category."""
    problems: list[str] = []
    where = "approval_matrix"
    keys = [a.key for a in matrix.authorities]
    levels = [a.level for a in matrix.authorities]
    if len(keys) != len(set(keys)):
        problems.append(f"{where}: duplicate authority keys")
    if len(levels) != len(set(levels)):
        problems.append(f"{where}: duplicate authority levels")
    elif sorted(levels) != list(range(1, len(levels) + 1)):
        # Escalation counts levels ("one level above the amount authority"): a gap would name no authority.
        problems.append(f"{where}: authority levels must be consecutive from 1")
    if levels != sorted(levels):
        problems.append(f"{where}: authority levels must ascend in list order")
    level_of = {a.key: a.level for a in matrix.authorities}
    product_keys = [p.key for p in matrix.products]
    if len(product_keys) != len(set(product_keys)):
        problems.append(f"{where}: duplicate product keys")
    if set(matrix.bands) != set(product_keys):
        problems.append(f"{where}: bands must be given for exactly the products {sorted(product_keys)}")
    for product, bands in matrix.bands.items():
        bounds = [b.up_to_inr for b in bands]
        if bounds.count(None) != 1 or bounds[-1] is not None:
            problems.append(f"{where}.bands.{product}: exactly one open band, and it last")
        closed = [b for b in bounds if b is not None]
        if closed != sorted(set(closed)) or len(closed) != len(set(closed)):
            problems.append(f"{where}.bands.{product}: up_to_inr must strictly ascend")
        for band in bands:
            if band.authority not in level_of:
                problems.append(f"{where}.bands.{product}: unknown authority {band.authority!r}")
        band_levels = [level_of.get(b.authority, 0) for b in bands]
        if band_levels != sorted(band_levels):
            problems.append(f"{where}.bands.{product}: the authority must not fall as the amount rises")
    own = product_categories or {}
    own_products = {p.case_product for p in matrix.products if p.case_product}
    if len(own_products) != len([p for p in matrix.products if p.case_product]):
        problems.append(f"{where}: two products are for the same case product")
    for case_product in sorted(own_products | {r.case_product for r in matrix.deviations if r.case_product}):
        if case_product not in own_products:
            problems.append(f"{where}: deviation rule for {case_product!r}, which has no product")
        elif case_product not in own:
            problems.append(f"{where}: product for {case_product!r}, which has no deviation categories")
    for case_product, wanted in [(None, categories), *[(k, v) for k, v in own.items() if k in own_products]]:
        rules = [r for r in matrix.deviations if r.case_product == case_product]
        rule_categories = [r.category for r in rules]
        suffix = f" for {case_product}" if case_product else ""
        if len(rule_categories) != len(set(rule_categories)):
            problems.append(f"{where}: duplicate deviation rule category{suffix}")
        for rule in rules:
            if rule.category not in wanted:
                problems.append(f"{where}: deviation rule{suffix} for unknown category {rule.category!r}")
        for category in sorted(wanted - set(rule_categories)):
            problems.append(f"{where}: deviation category {category!r} has no rule{suffix}")
    for rule in matrix.deviations:
        if rule.at_least and rule.at_least not in level_of:
            problems.append(f"{where}: deviation rule {rule.category!r} names unknown authority {rule.at_least!r}")
    if facilities is not None:
        seen: dict[str, int] = {}
        for p in matrix.products:
            for f in p.facilities:
                seen[f] = seen.get(f, 0) + 1
                if f not in facilities:
                    problems.append(f"{where}.products.{p.key}: unknown facility {f!r}")
        for f in sorted(facilities):
            if seen.get(f, 0) != 1:
                problems.append(f"{where}: facility {f!r} must belong to exactly one product")
    if matrix.status == "active":
        rows = [*matrix.authorities, *[b for bands in matrix.bands.values() for b in bands], *matrix.deviations]
        if any(r.status == "provisional" for r in rows):
            problems.append(f"{where}: an active matrix may not keep provisional rows")
    return problems


SECTION_MODELS: dict[str, type[BaseModel]] = {
    "policy": PolicySection,
    "checklist_taxonomy": ChecklistTaxonomySection,
    "document_types": DocumentTypesSection,
    "document_ages": DocumentAgesSection,
    "tolerances": TolerancesSection,
    "alignment": AlignmentSection,
    "txn_classification": TxnClassificationSection,
    "bank_conduct": BankConductSection,
    "crosschecks": CrossChecksSection,
    "cam": CamSectionConfig,
    "statements": StatementsSection,
    "approval_matrix": ApprovalMatrixSection,
    "verification_fields": VerificationFieldsConfig,
    "lap_grids": LapGridsSection,
    "lap_income_programs": LapIncomeSection,
    "user_document_types": UserDocumentTypesSection,
}


#: What a checklist item of each product may name, by product id (engine/intake.py `checklist_terms`):
#: its customer_types, case_types, declared (the form's single fields), rows (its repeating sections) and
#: named_in (its `parties` fields, as `<section>.<field>`).
ChecklistTerms = dict[str, dict[str, set[str]]]


def checklist_problems(checklist: ChecklistTaxonomySection, terms: ChecklistTerms | None) -> list[str]:
    """Each item's section is one of the checklist's, and every id its applicability names is one its
    products define (config/app.yaml and config/intake.yaml), when the caller has `terms`."""
    problems = [f"checklist_taxonomy.{item.id}: category {item.category!r} is not one of the sections"
                for item in checklist.items if item.category not in checklist.sections]
    if terms is None:
        return problems
    for item in checklist.items:
        where = f"checklist_taxonomy.{item.id}"
        owners = [terms[p] for p in item.products if p in terms] or list(terms.values())

        def known(kind: str) -> set[str]:
            return set().union(*(o.get(kind, set()) for o in owners))

        cond = item.when_any
        named = item.coverage.named_in if item.coverage else []
        checks = [("customer_types", item.customer_types, "unknown customer type"),
                  ("case_types", [*item.case_types, *(cond.case_types if cond else [])], "unknown case type"),
                  ("declared", cond.declared if cond else [], "declares unknown value"),
                  ("rows", cond.rows if cond else [], "unknown repeating section"),
                  ("named_in", named, "unknown parties field")]
        for kind, ids, what in checks:
            problems += [f"{where}: {what} {i!r}" for i in ids if i not in known(kind)]
        if cond is not None and cond.is_empty():
            problems.append(f"{where}: when_any names no condition")
        if named and item.coverage.kind != "parties":
            problems.append(f"{where}: named_in is for a parties coverage")
    return problems


def cross_check(sections: dict[str, BaseModel], ingestion: dict[str, dict] | None = None,
                facilities: set[str] | None = None, products: set[str] | None = None,
                checklist_terms: ChecklistTerms | None = None) -> list[str]:
    """References between sections that must resolve. Returns problems. `facilities` and `products` are
    the ids config/app.yaml defines, and `checklist_terms` what each product's checklist items may name,
    when the caller has them."""
    problems: list[str] = []
    txn = sections.get("txn_classification")
    if isinstance(txn, TxnClassificationSection):
        problems += txn.problems()
        conduct = sections.get("bank_conduct")
        if isinstance(conduct, BankConductSection):
            debit_ids = {c.id for c in txn.categories if c.direction == "debit"}
            problems += [f"bank_conduct.statutory_due_day: {c!r} is not a debit category of txn_classification"
                         for c in conduct.statutory_due_day if c not in debit_ids]
        align = sections.get("alignment")
        credit_ids = {c.id for c in txn.categories if c.direction == "credit"}
        for ex in getattr(align, "bank_credit_exclusions", []):
            problems += [f"alignment.bank_credit_exclusions.{ex.id}: {c!r} is not a credit category of txn_classification"
                         for c in ex.categories if c not in credit_ids]
    checklist = sections["checklist_taxonomy"]
    types = sections["document_types"]
    assert isinstance(checklist, ChecklistTaxonomySection) and isinstance(types, DocumentTypesSection)
    item_ids = {item.id for item in checklist.items}
    if products is not None:
        problems += [f"checklist_taxonomy.{item.id}: unknown product {pid!r}"
                     for item in checklist.items for pid in item.products if pid not in products]
    problems += checklist_problems(checklist, checklist_terms)
    type_ids = [t.id for t in types.types]
    if len(type_ids) != len(set(type_ids)):
        problems.append("document_types: duplicate type ids")
    for t in types.types:
        for item in t.satisfies:
            if item not in item_ids:
                problems.append(f"document_types.{t.id}: satisfies unknown checklist item {item!r}")
        if t.provenance is None:
            problems.append(f"document_types.{t.id}: needs a provenance")
    user_types = sections.get("user_document_types")
    if isinstance(user_types, UserDocumentTypesSection):
        problems += user_types.problems()
        configured = {" ".join(t.name.split()).casefold() for t in types.types}
        for t in user_types.types:
            if products is not None and t.product not in products:
                problems.append(f"user_document_types.{t.id}: unknown product {t.product!r}")
            if " ".join(t.name.split()).casefold() in configured:
                problems.append(f"user_document_types.{t.id}: {t.name!r} is a configured document type")
    if ingestion is not None:
        ingest_ids = [d["document_type"] for d in ingestion["document_types"]["documents"]]
        engine_only = {t.id for t in types.types if t.group == "origination"}
        if sorted(ingest_ids) != sorted(set(type_ids) - engine_only):
            problems.append(f"document_types: ids differ from config/ingestion/document_types.json "
                            f"(only in one: {sorted(set(ingest_ids) ^ (set(type_ids) - engine_only))})")
        if products is not None:
            # A type the classifier gives only to some products' cases names products config/app.yaml defines.
            problems += [f"ingestion document_types.{d['document_type']}: unknown product {pid!r}"
                         for d in ingestion["document_types"]["documents"] for pid in d.get("products") or []
                         if pid not in products]
    statements_cfg = sections.get("statements")
    if isinstance(statements_cfg, StatementsSection):
        problems += [f"statements.spread_basis: unknown document type {tid!r}"
                     for tid in statements_cfg.spread_basis if tid not in type_ids]
    covered = {item for t in types.types for item in t.satisfies}
    for item in sorted(item_ids - covered):
        problems.append(f"checklist item {item!r} is satisfied by no document type")
    if checklist.lap is not None:
        problems += lap_checklist_problems(checklist.lap, set(type_ids), item_ids)
    ages = sections["document_ages"]
    assert isinstance(ages, DocumentAgesSection)
    for age in ages.ages:
        if age.type_id not in type_ids:
            problems.append(f"document_ages: unknown type {age.type_id!r}")
    for rule in ages.validity:
        if rule.type_id not in type_ids:
            problems.append(f"document_ages: validity rule for unknown type {rule.type_id!r}")
    policy = sections["policy"]
    assert isinstance(policy, PolicySection)
    ratio_keys = {r.key for r in policy.ratios}
    categories = {c.key for c in policy.deviation_categories}
    norm_ids = [n.id for n in policy.norms]
    if len(norm_ids) != len(set(norm_ids)):
        problems.append("policy: duplicate norm ids")
    for norm in policy.norms:
        where = f"policy.norms.{norm.id}"
        if norm.ratio and norm.ratio not in ratio_keys:
            problems.append(f"{where}: unknown ratio {norm.ratio!r}")
        if not norm.ratio and (norm.label is None or norm.kind is None or norm.threshold is None):
            problems.append(f"{where}: a norm without a ratio needs label, kind and threshold")
        if norm.category not in categories:
            problems.append(f"{where}: unknown deviation category {norm.category!r}")
        if not norm.ratio and (norm.source is None or norm.status is None):
            problems.append(f"{where}: needs a source and status")
        try:
            tree = ast.parse(norm.expression, mode="eval")
        except SyntaxError as e:
            problems.append(f"{where}: expression does not parse ({e.msg})")
            continue
        if unsupported_nodes(tree):
            problems.append(f"{where}: unsupported expression ({', '.join(sorted(set(unsupported_nodes(tree))))})")
            continue
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        for name in sorted(names - POLICY_INPUTS):
            problems.append(f"{where}: unknown input {name!r}")
        if norm.non_positive_denominator == "deviation" and not any(
                isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) for n in ast.walk(tree)):
            problems.append(f"{where}: non_positive_denominator needs a division")
        if norm.applies_when == "turnover_method":
            expected = policy.working_capital.turnover_requirement_pct - policy.working_capital.turnover_margin_pct
            if norm.unit != "%" or norm.threshold != expected:
                problems.append(f"{where}: threshold differs from the turnover method ({expected:g}%)")
    if policy.lap is not None:
        from ..lap.config import load_lap_config  # the form's own lists: bootstrap configuration

        form = load_lap_config()
        problems += lap_problems(
            policy.lap, profiles=set(form.option_ids("profiles")), roles=set(form.option_ids("roles")),
            case_types=set(form.option_ids("case_types")), property_types=set(form.option_ids("property_types")),
            end_uses=set(form.option_ids("end_uses")))
    matrix = sections.get("approval_matrix")
    if matrix is not None:
        assert isinstance(matrix, ApprovalMatrixSection)
        lap_categories = {c.key for c in policy.lap.deviation_categories} if policy.lap else set()
        problems += matrix_problems(matrix, categories, facilities, {"lap": lap_categories} if policy.lap else {})
    tolerances = sections["tolerances"]
    checks = sections["crosschecks"]
    assert isinstance(tolerances, TolerancesSection) and isinstance(checks, CrossChecksSection)
    tolerance_keys = {tol.key for tol in tolerances.tolerances}
    rule_ids = [rule.id for rule in [*checks.rules, *checks.lap_rules]]
    if len(rule_ids) != len(set(rule_ids)):
        problems.append("crosschecks: duplicate rule ids")
    for rule in [*checks.rules, *checks.lap_rules]:
        if not (rule.finding_title or "").strip():
            problems.append(f"crosschecks.{rule.id}: needs a finding_title")
        if rule.tolerance and rule.tolerance not in tolerance_keys:
            problems.append(f"crosschecks.{rule.id}: unknown tolerance {rule.tolerance!r}")
        if rule.comparison == "tolerance" and not rule.tolerance:
            problems.append(f"crosschecks.{rule.id}: a tolerance comparison needs a tolerance")
        # The application message is not a document type but a source (F-04); nor are the documents of
        # the types people made on an appraisal, one source for the identity rules that list them (F-19.10).
        for source in rule.sources:
            if source not in type_ids and source != "case_documents":
                problems.append(f"crosschecks.{rule.id}: unknown source {source!r}")
    fields = sections.get("verification_fields")
    if isinstance(fields, VerificationFieldsConfig):
        field_ids = [f.id for f in fields.verification_fields]
        if len(field_ids) != len(set(field_ids)):
            problems.append("verification_fields: duplicate field ids")
        # Both kinds of finding share the board and the findings table, keyed by rule id.
        problems += [f"verification_fields.{fid}: the id of a cross-check rule too"
                     for fid in sorted(set(field_ids) & set(rule_ids))]
        for f in fields.verification_fields:
            specs = [f.compare, *(w.compare for w in (f.windows.completed_years, f.windows.year_to_date) if w),
                     *(a.compare for a in f.attributes.values()), *f.sources]
            problems += [f"verification_fields.{f.id}: unknown tolerance {s.tolerance!r}"
                         for s in specs if s.tolerance and s.tolerance not in tolerance_keys]
        # Every path must name a field, a table column or a statement line the documents are read for, every
        # comparison must suit the kind of value it compares, and every row filter, row selector and match
        # key must name something there (engine/xv_catalogue.py).
        if ingestion is not None and "document_types" in ingestion:
            from .. import xv_catalogue
            statements = sections.get("statements")
            problems += xv_catalogue.problems(
                fields, xv_catalogue.build(ingestion["document_types"]),
                statements if isinstance(statements, StatementsSection) else None)
    return problems

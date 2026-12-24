"""Checklist, queries, findings and review (FRD F-12 to F-14, F-17, F-19)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import Evidence

ChecklistStatus = Literal["satisfied", "insufficient", "missing", "in_review", "waived"]


class ChecklistItemState(BaseModel):
    item_id: str
    name: str
    section: str
    blocking: bool
    weight: int
    status: ChecklistStatus
    deficiency: str | None = None
    """Stated for insufficient and missing items (F-13.1)."""
    document_ids: list[str] = Field(default_factory=list)
    why: str
    basis: str
    stage: str | None = None
    """Loan against property: the bank stage the item is needed by (L-06.4). None on business banking."""
    request: str | None = None
    """Loan against property: what to ask for, naming whom it is for (L-06.3). None on business banking,
    whose request is on the item's definition."""


class NotApplicableItem(BaseModel):
    """Loan against property: an item that does not apply to an applicant, a property or the case,
    and why (L-06.5)."""

    item_id: str
    name: str
    group: str
    """The applicant, property or case it was considered for, as the checklist's groups name them."""
    reason: str


class Readiness(BaseModel):
    """F-13.4: weighted proportion satisfied, against the configured gate."""

    score_pct: float
    gate_pct: int
    gate_met: bool
    blocking_open: int
    provisional: bool
    """True while constitution or product is unconfirmed (F-12.3)."""
    items: list[ChecklistItemState]
    ready_for_credit: bool = False
    """F-13.5: every item satisfied or waived, on a confirmed checklist."""
    groups: list[str] = Field(default_factory=list)
    """Loan against property: the items' `section` values in display order (each applicant, each
    property, then the case). Empty on business banking, which orders by the taxonomy's sections."""
    not_applicable: list[NotApplicableItem] = Field(default_factory=list)
    """Loan against property: the items that do not apply, each with its reason (L-06.5)."""


class QueryItem(BaseModel):
    """One line of the pre-login query list (F-14)."""

    id: str
    case_id: str
    group: Literal["documents_needed", "documents_to_redo", "clarifications"]
    text: str
    source_kind: Literal["checklist", "quality", "label", "party", "finding", "cam", "required_field"]
    source_ref: str
    evidence: list[Evidence] = Field(default_factory=list)
    resolved: bool = False
    """No longer open: its need was met, or it no longer applies (`no_longer_needed`)."""
    no_longer_needed: bool = False
    """A loan against property item that dropped out because it no longer applies to the case (its
    checklist item or its cross-check is not part of the case's list any more), not because it was met.
    Always false for business banking. Implies `resolved`."""


Outcome = Literal["pass", "fail", "incomplete", "not_applicable", "error"]
"""error: the check itself could not run (an evaluator failed); the other checks still ran."""
Severity = Literal["serious", "moderate", "mild"]


CheckArea = Literal["identity", "authority", "turnover", "tax", "financials", "accounts", "obligations", "income",
                    "property"]
"""`income` and `property`: a loan against property case's areas (engine/lap/crosschecks/)."""
Provenance = Literal["declared", "borrower_supplied", "independent"]
"""Where a document comes from (config/document_types.yaml): declared by the RM or the
borrower, supplied by the borrower, or obtained independently (bureau, partner reports)."""


SideRole = Literal["judged", "reference", "unstated"]


class FindingSide(BaseModel):
    label: str
    value: str | float | None
    evidence: list[Evidence] = Field(default_factory=list)
    relies_on_manual: bool = False
    awaiting_review: bool = False
    """The value is still waiting for a person's review (F-17.2): the check
    is incomplete until it is confirmed or corrected."""
    differs: bool = False
    """This side disagrees with the rest (the minority value of a failed check)."""
    field_ids: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    """The document types the value comes from (the RM's sourcing message is application_message)."""
    role: SideRole = "judged"
    """judged: compared; reference: shown beside the compared sources, never judged; unstated: a source
    the check requires that states nothing for this period (no value)."""


class EvidenceRow(BaseModel):
    """One extracted row behind a headline value, with the page it was read from."""

    cells: list[str | float | None]
    evidence: list[Evidence] = Field(default_factory=list)
    kind: Literal["row", "total", "excluded"] = "row"
    """`excluded`: a line removed to reach the headline (a loan disbursal, an own-account
    transfer, a reversal); `total`: the aggregate the headline is."""


class SourceColumn(BaseModel):
    """One source a finding compared, as a column of its card (F-19.3)."""

    key: str
    label: str
    sources: list[str] = Field(default_factory=list)
    """Document type ids behind the value."""
    provenance: list[Provenance] = Field(default_factory=list)
    value: str | float | None = None
    unit: Literal["inr", "text", "count", "date"] = "text"
    """How the value is written: rupees in Indian units, text as given, a count, a date."""
    coverage: str | None = None
    """What the value covers: a period, "12 of 12 returns filed", the accounts."""
    differs: bool = False
    relies_on_manual: bool = False
    awaiting_review: bool = False
    field_ids: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    """Where the value can be traced; the first is the page "Trace to the source" opens."""
    row_columns: list[str] = Field(default_factory=list)
    """Headings of `rows`."""
    rows: list[EvidenceRow] = Field(default_factory=list)
    """The extracted rows behind the value, and the lines excluded to reach it."""
    role: SideRole = "judged"
    """As its side's role: a reference source, or a required source that states nothing (its coverage
    says why), is shown beside the compared ones and never judged."""


class GapLeg(BaseModel):
    """How far one source is from another: one leg of a comparison."""

    label: str
    """"Gap against bank credits", or the line compared."""
    amount: float | None = None
    """The difference in rupees."""
    pct: float | None = None
    """The difference as a percentage of `base`."""
    base: str | None = None
    """What the percentage is of, as written after "of": "audited", "declared"."""
    legs: str
    """The two sources compared, for "breached on ...": "audited against bank credits"."""
    breached: bool = False
    """Beyond the rule's tolerance."""
    tolerance: str | None = Field(default=None, exclude_if=lambda v: v is None)
    """The limit this leg was held to, where legs have their own ("2%"); else the finding's gap_tolerance.
    Left out where there is none."""


class FindingDetailRow(BaseModel):
    label: str
    cells: list[str | float | None]
    flagged: bool = False
    """The row is one of the reasons the check failed."""
    flagged_cells: list[int] = []
    """Which of the row's cells (by position) are the reason, where the row says more than one thing
    (a name's middle name missing, its first and last names the same)."""
    evidence: list[Evidence] = Field(default_factory=list)
    """Where the row was read: every page of every document that names it."""
    cell_evidence: list[list[Evidence]] = Field(default_factory=list)
    """Where each cell was read, by position: the page that states a value or names a member; for a
    list that does not name the member, the pages of that list. Empty where a cell has no page."""


class FindingDetail(BaseModel):
    """The line-by-line comparison behind a finding: months, people, years."""

    columns: list[str]
    """Headings of the cells; the row label has none."""
    rows: list[FindingDetailRow]


class XvFact(BaseModel):
    """One figure on an area's overview card: a short source label and its value."""

    label: str
    value: str | float | None = None
    unit: Literal["inr", "text", "count", "date"] = "text"
    differs: bool = False


class XvHighlight(BaseModel):
    """A key-figure line on an area's overview card, from one finding: what it compares, the
    figures side by side, and a short note ("25.0% apart · tolerance 10%", "declared, no statement")."""

    finding_id: str
    rule_id: str
    outcome: Outcome
    label: str
    facts: list[XvFact] = Field(default_factory=list)
    note: str | None = None


class Finding(BaseModel):
    """A cross-check or policy outcome (F-19, F-20)."""

    id: str
    case_id: str
    rule_id: str
    title: str
    area: CheckArea = "identity"
    scope: str | None = None
    """What one run of the rule covers: a financial year, a window of months."""
    outcome: Outcome
    severity: Severity
    blocking: bool
    case_field: str | None = None
    """The case header identifier (pan, gstin, cin) the agreed value of this check can be recorded onto."""
    explanation: str
    sides: list[FindingSide]
    detail: FindingDetail | None = None
    missing: list[str] = Field(default_factory=list)
    """Documents the check needs that are not on file (F-19.3, incomplete)."""
    tolerance: str | None = None
    config_version: str | None = None
    run_id: str | None = None
    query: str | None = None
    """What to ask the customer about a failure (F-19.5), if the rule says."""
    # The card (the cross-verification board): presentation of the outcome above, never an input to it.
    ref: str | None = None
    """XV-<case number>-<sequence>: given when the rule first fails on the case, kept across re-runs."""
    finding_title: str | None = None
    """The plain-English title of the finding (config: finding_title)."""
    compares: str | None = None
    """What the rule compares, in words (the rule's title)."""
    policy_ref: str | None = None
    columns: list[SourceColumn] = Field(default_factory=list)
    """Each source compared, side by side (2 to 4)."""
    gaps: list[GapLeg] = Field(default_factory=list)
    gap_tolerance: str | None = None
    """The configured tolerance the gaps are measured against, as written ("10%", "5%")."""
    mismatch: str | None = None
    """For a check without an amount: the difference in words."""
    reference: str | None = None
    """For an identifier check: the value most sources give; differing characters are marked against it."""
    amount: float | None = None
    """The size of the gap in rupees, for ranking; None when the check has no amount."""
    request: str | None = None
    """For an incomplete check: what would complete it (a document, months of returns)."""
    highlights: list[XvHighlight] = Field(default_factory=list)
    """Its key-figure lines for the area's overview card (none, one, or one per lender or account)."""


XvDecisionKind = Literal["accept", "dismiss", "escalate"]


class XvDecision(BaseModel):
    """A person's decision on a discrepancy, with the comment every decision needs."""

    decision: XvDecisionKind
    comment: str
    by: str
    by_name: str
    at: str


class XvChange(BaseModel):
    """One figure behind a finding that changed after it was decided: a source's value, or a row's cells."""

    item: str
    was: list[str | float | None]
    now: list[str | float | None]


class XvReopened(BaseModel):
    """A decided finding reopened because the evidence behind it changed (a revised document, a corrected
    value): the earlier decision, kept in the decision log too, and what changed."""

    at: str
    previous: XvDecision
    changed: list[XvChange] = Field(default_factory=list)


class XvItem(BaseModel):
    """One finding of the latest run, with its review state, as the board shows it."""

    finding: Finding
    rank: int | None = None
    """Discrepancies only: the rank within its area, 1 being the greatest credit impact."""
    review_item_id: str | None = None
    decision: XvDecision | None = None
    """The decision that closed it: accept (a valid finding) or dismiss (not valid)."""
    escalation: XvDecision | None = None
    """The latest escalation; the finding stays open until accepted or dismissed."""
    adjudicated: bool = False
    in_query_list: bool = False
    """Incomplete checks: whether its request has been added to the query list."""
    reopened: XvReopened | None = None
    """Set while a finding reopened by changed evidence waits for its new decision."""


class XvRun(BaseModel):
    id: str
    at: str
    rules: int
    sources: int
    """Distinct source document types the rules compared."""


class XvCounts(BaseModel):
    serious: int
    moderate: int
    mild: int
    """Discrepancies of each severity not yet adjudicated."""
    adjudicated: int
    total: int
    """Discrepancies accepted or dismissed, out of all discrepancies."""
    blocking_open: int


XvAreaStatus = Literal["open", "decided", "incomplete", "clear"]


class XvArea(BaseModel):
    """One area of the board (identity, turnover, bank accounts, existing obligations) as its
    overview card shows it, counted from the area's findings of the latest run."""

    area: CheckArea
    rules: int
    """Enabled rules in the area."""
    discrepancies: int
    open: int
    """Discrepancies not yet accepted or dismissed."""
    serious: int
    moderate: int
    mild: int
    """Open discrepancies of each severity."""
    blocking_open: int
    adjudicated: int
    incomplete: int
    passed: int
    not_applicable: int
    top_finding_id: str | None = None
    """The open discrepancy with the greatest credit impact; if every one is decided, the greatest of them."""
    highlights: list[XvHighlight] = Field(default_factory=list)
    """Up to three key-figure lines: from open discrepancies in rank order, then decided ones, then
    checks that could not run, then passed checks."""
    status: XvAreaStatus
    """open: a discrepancy is open; decided: every discrepancy is decided; incomplete: none, but a
    check could not run; clear: every check passed or did not apply."""


class CrossVerificationView(BaseModel):
    """The cross-verification board for one case (F-19): every finding of the latest run by area,
    discrepancies ranked by credit impact within each area, and whether submission is blocked."""

    case_id: str
    run: XvRun | None
    areas: list[XvArea] = Field(default_factory=list)
    """The board's areas in order, each with its overview counts."""
    items: list[XvItem]
    """By area, in the areas' order; within an area: discrepancies by credit impact, then the checks
    that could not run, the passed ones and those that did not apply, in configured order."""
    counts: XvCounts
    blocked: bool
    """A blocking discrepancy is not yet accepted or dismissed."""
    first_blocking: str | None = None
    """The open blocking discrepancy with the greatest credit impact: what the banner points to."""
    top_finding_id: str | None = None
    """The card expanded when the board opens: the first card on the board, the greatest discrepancy
    of the first area with an open one (else of the first area with any)."""


class XvDecisionRequest(BaseModel):
    decision: XvDecisionKind
    comment: str = Field(min_length=3)


class XvQueryRequest(BaseModel):
    ref: str
    """The finding's id (incomplete checks have no XV reference)."""


ReviewKind = Literal["type", "mapping", "field", "quality", "party", "split", "manual_entry", "finding", "transactions",
                     "integrity", "verification"]
ReviewDecision = Literal["confirm", "correct", "waive", "assign"]


class FigureEditAttachment(BaseModel):
    """The paper a changed figure rests on, kept with the case outside its documents."""

    name: str
    size: int
    content_type: str


class FigureEdit(BaseModel):
    """A figure a person changed (engine/figure_edits.py): what it was, what it is now, why, and the
    paper attached, for the checker to approve or send back."""

    field_value_id: str
    document_id: str
    field: str
    from_value: str | int | float | None = None
    to_value: str | int | float | None = None
    reason: str
    maker_name: str
    at: str
    attachment: FigureEditAttachment | None = None


class ReviewItem(BaseModel):
    """Something waiting for a person (F-17.4)."""

    id: str
    case_id: str
    kind: ReviewKind
    ref: str
    summary: str
    created_at: str
    status: Literal["open", "decided"]
    decision: ReviewDecision | None = None
    reason: str | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    maker: str | None = None
    """For manual entry: the maker, who may not be the checker (F-03.4)."""
    escalated: bool = False
    """A finding escalated to the Credit Manager from the cross-verification board."""
    edit: FigureEdit | None = None
    """For a changed figure (manual_entry on a field): the change, for the checker."""


class ReviewDecisionRequest(BaseModel):
    decision: ReviewDecision
    reason: str | None = None
    value: str | float | int | bool | None = None
    """The corrected value, the assigned type id, or (party items) the
    party id the document belongs to."""
    values: dict[str, str | float | int | bool | None] | None = None
    """Manual entry (F-07.5): the maker's values for an unreadable
    document, by dictionary field, posted as "correct" on its quality item.
    A different person with the checker permission confirms them."""

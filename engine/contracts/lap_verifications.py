"""Loan against property: the legal, technical and RCU verifications of a case and how each stands
(docs/lap-functional-requirements.md L-15; config/lap_verifications.yaml)."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

VENDOR_MAX_CHARS = 120
REMARKS_MAX_CHARS = 1000
REASON_MIN_CHARS = 3
REASON_MAX_CHARS = 500

NotNeeded = Literal["property_removed", "not_proposed"]
"""Why a task is no longer needed: its property is no longer on the case, or the configuration no longer
proposes it for the case (fewer valuers for the loan amount, or a kind no longer configured)."""


class LapVerificationLabel(BaseModel):
    id: str
    label: str
    """A key of terminology/rbl.yaml: the screen words it."""


class LapVerificationKind(LapVerificationLabel):
    scope: Literal["property", "case", "applicant"]
    outcomes: list[str] = Field(default_factory=list)
    """The outcomes this kind of report may carry, in order (ids of `LapVerifications.outcomes`)."""
    slot_label: str | None = None
    """A key of terminology/rbl.yaml naming each of several tasks of the kind ("Valuer {n}"); None when
    the kind has one task per scope."""


class LapVerificationDocument(BaseModel):
    """A document on the case a task's report can be linked to."""

    id: str
    file_name: str
    page_from: int
    page_to: int
    types: list[str]
    """The document types the reader found it to be (valuation_report, fi_report ...)."""


class LapReportValue(BaseModel):
    """One field of a report as read: its value, where on the report it came from, and whether a person has
    still to confirm it."""

    field: str
    label: str
    """A key of terminology/rbl.yaml."""
    format: Literal["text", "inr", "number"] = "text"
    value: str | float | int | None = None
    """None when the report has no value for it (the screen says "not read")."""
    page: int | None = None
    document_id: str
    awaiting_review: bool = False
    """The value was read but has not been confirmed or corrected by a person (F-17.2)."""
    corrected: bool = False


class LapReportTable(BaseModel):
    table: str
    label: str
    columns: list[str]
    """Terminology keys of the column headings."""
    column_ids: list[str]
    rows: list[list[str | float | int | None]]
    pages: list[int | None]
    """The page each row was read from, in the rows' order."""
    document_id: str
    awaiting_review: bool = False


class LapReportDocument(BaseModel):
    """A report of the case with the values the configuration shows of it."""

    document_id: str
    type: str
    label: str | None = None
    """For a related document, a key of terminology/rbl.yaml naming its type."""
    values: list[LapReportValue]
    tables: list[LapReportTable]


class LapOutcomeEvidence(BaseModel):
    """What the outcome was read from."""

    field: str
    label: str
    value: str
    document_id: str
    page: int | None = None
    awaiting_review: bool = False


class LapVerificationReport(BaseModel):
    """What a task's linked report says (L-15.5), and the documents shown beside it."""

    primary: LapReportDocument
    related: list[LapReportDocument] = Field(default_factory=list)
    related_missing: list[str] = Field(default_factory=list)
    """Keys of terminology/rbl.yaml naming the related document types the case does not have."""


class LapRcuReason(BaseModel):
    code: str
    """A rule id or a risk reason (integrity, label_mismatch, failed_finding)."""
    label: str
    """A key of terminology/rbl.yaml."""
    detail: str | None = None


class LapRcuPick(BaseModel):
    document_id: str
    file_name: str
    page_from: int
    page_to: int
    types: list[str]
    reasons: list[LapRcuReason]
    added_since_initiation: bool = False


class LapRcuPack(BaseModel):
    """The documents risk containment is asked to look at (L-15.2)."""

    status: Literal["provisional", "confirmed"]
    frozen_at: str | None = None
    """When the pack was fixed (risk containment initiated); None while it follows the case."""
    picks: list[LapRcuPick]


class LapVerificationTask(BaseModel):
    id: str
    kind: str
    scope: str
    """The property's key (p1, p2 ...), the applicant's (a1 ...) or `case`."""
    scope_label: str | None = None
    """The property or applicant as the case names it ("Property 1 · Pune 411038", "Meera Joshi · Applicant"),
    kept as last named once taken off; None for the case."""
    slot: int
    """Which of its kind's tasks for the scope (the valuer's number); 1 when there is one."""
    needed: bool
    not_needed: NotNeeded | None = None
    status: str
    vendor: str | None = None
    date_initiated: dt.date | None = None
    date_report_received: dt.date | None = None
    outcome: str | None = None
    remarks: str | None = None
    document_id: str | None = None
    linked_by: str | None = None
    """Who linked the report: `system` when the engine did, else the person's id; None while none is linked."""
    outcome_read: str | None = None
    """The outcome the engine read from the linked report (never the outcome a person recorded)."""
    outcome_read_evidence: LapOutcomeEvidence | None = None
    flagged: bool = False
    """The outcome (recorded, else read) is one that needs review, and the task is not yet reviewed."""
    review_item_id: str | None = None
    report: LapVerificationReport | None = None
    rcu: LapRcuPack | None = None
    reports: list[str]
    """Documents on the case that answer this task (its kind's report type, for this applicant or property):
    offered to be linked (L-15.4). Empty when none has been received."""
    changed_at: str | None = None
    """When a person last changed it; None while it stands as proposed."""
    changed_by: str | None = None
    changed_by_name: str | None = None


class LapVerifications(BaseModel):
    """A case's verifications, with the configuration's words for them."""

    case_id: str
    kinds: list[LapVerificationKind]
    statuses: list[LapVerificationLabel]
    """In order; a task starts at the first."""
    outcomes: list[LapVerificationLabel]
    review_outcomes: list[str] = Field(default_factory=list)
    outcome_from: str
    """The status from which an outcome may be recorded (a report has been received)."""
    tasks: list[LapVerificationTask]
    """The case's properties in their order (a property no longer on the case after them), then the case;
    within each, the kinds in their configured order."""
    documents: list[LapVerificationDocument]


class LapVerificationChange(BaseModel):
    """A change to a verification task: only the fields sent change (null clears one), with the reason,
    which is kept with the change in the decision log."""

    model_config = ConfigDict(extra="forbid")

    status: str | None = None
    vendor: str | None = Field(default=None, max_length=VENDOR_MAX_CHARS)
    date_initiated: dt.date | None = None
    date_report_received: dt.date | None = None
    outcome: str | None = None
    remarks: str | None = Field(default=None, max_length=REMARKS_MAX_CHARS)
    document_id: str | None = None
    reason: str = Field(max_length=REASON_MAX_CHARS)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        if len(value.strip()) < REASON_MIN_CHARS:
            raise ValueError(f"a reason of at least {REASON_MIN_CHARS} characters is needed")
        return value.strip()

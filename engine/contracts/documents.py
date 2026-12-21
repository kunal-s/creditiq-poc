"""Files, logical documents and extracted values (FRD F-02, F-05, F-07 to F-09, F-15)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import Evidence, Grade
from .ingest import IngestIntegrityFacts, IngestIntegrityFinding

FileStatus = Literal["registered", "duplicate", "ignored", "rejected", "exception"]

DocStatus = Literal[
    "received",
    "graded",
    "split",
    "classified",
    "unclassified",
    "extracted",
    "accepted",
    "in_review",
    "in_exception",
    "superseded",
    "duplicate",
]

ExitTier = Literal["signals", "layout", "model", "person", "sibling", "none"]
"""sibling: found inside a file another type was read as, on its own pages (F-08.1)."""


IntegrityState = Literal["passed", "review_recommended", "suspicious", "suspicious_high", "incomplete",
                         "failed", "not_checked", "not_applicable"]


class IntegrityStatus(BaseModel):
    """F-07A: what a file's integrity checks come to, said once (engine.integrity_status)."""

    state: IntegrityState
    suspicious: list[str] = Field(default_factory=list)
    """Checks that stand out and count: evidence from the file itself."""
    informational: list[str] = Field(default_factory=list)
    """Listed-only observations, such as the program that made the file."""
    pending: list[str] = Field(default_factory=list)
    """Checks that have not run on this file."""
    unconfigured: list[str] = Field(default_factory=list)
    """Of those, the ones the configuration the file ran under did not name: publishing the
    configuration comes before running them."""
    failed: list[str] = Field(default_factory=list)
    """Checks that could not run."""
    stopped: bool = False
    """Processing of the file stopped before it finished."""
    passed: int = 0
    not_applicable: int = 0
    score: int | None = None
    """Evidence strength, 0 to the configured cap (never 100): how strongly the file
    contradicts itself. Uncalibrated, and not the chance a document was altered.
    None when the published configuration sets no scoring."""
    band: Literal["none", "weak", "moderate", "strong"] | None = None
    score_parts: list[ScorePart] = Field(default_factory=list)


class ScorePart(BaseModel):
    """One suspicious indicator's share of the evidence strength."""

    code: str
    family: str
    points: float
    """Its impact times its tier, before it is combined."""
    adds: float
    """What it adds to the strength once combined with the others."""


IntegrityDecision = Literal["genuine", "altered", "unclear", "not_completed"]


class IntegrityReview(BaseModel):
    """F-07A: a person's conclusion on a file, after looking at its evidence. Never set by
    the checks; the latest recorded is shown, every one is kept."""

    decision: IntegrityDecision
    reason: str
    decided_by: str
    decided_at: str


class IntegrityReviewRequest(BaseModel):
    decision: IntegrityDecision
    reason: str = ""


class FileRecord(BaseModel):
    """Bytes as received (F-05). Every file ends in a visible state (F-05.5)."""

    id: str
    case_id: str
    sha256: str
    original_name: str
    archive_path: str | None = None
    content_type: str
    size_bytes: int
    channel: str
    uploaded_by: str
    uploaded_at: str
    status: FileStatus
    reason: str | None = None
    duplicate_of: str | None = None
    label_hint: str | None = None
    integrity: list[IngestIntegrityFinding] = Field(default_factory=list)
    """F-07A: what the file's own bytes said about its history, checked before
    anything was read from it. Empty until the file has been processed."""
    integrity_recommendation: str | None = None
    integrity_facts: IngestIntegrityFacts | None = None
    """What the file says about itself: the records its integrity checks read."""
    integrity_status: IntegrityStatus | None = None
    """What its integrity checks come to, against the published configuration."""
    integrity_review: IntegrityReview | None = None
    """A person's latest conclusion on the file, if any."""


class PageInfo(BaseModel):
    n: int = Field(ge=1)
    route: Literal["text", "ocr", "sheet"]
    grade: Grade
    reasons: list[str] = Field(default_factory=list)
    """Reason codes for grades C and U (F-07.4)."""
    ocr_confidence: float | None = None


class Candidate(BaseModel):
    type_id: str
    confidence: float


class Classification(BaseModel):
    """F-09.4: what was found, how it exited, and the runners-up."""

    types: list[str]
    """Empty means unclassified (goes to review, F-09.5). Several means the
    document satisfies several requirements (F-09.2)."""
    confidence: float
    exit_tier: ExitTier
    signals: list[str] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list, max_length=3)
    why_unclassified: Literal["model_unavailable", "no_model", "model_found_none", "model_blocked",
                              "signals_weak"] | None = None
    """Why no type was decided, so a reader is told rather than left to guess:
    the classifier's model gave no answer, none is set up, it found none of the
    listed types, it suggested one the document lacks the marks of, or the
    document's own words matched no type well enough. None once classified."""


class DocumentPeriod(BaseModel):
    """The period a document covers (decision 14): as read from its own pages, or as a person set it (Story 7.2)."""

    start: str | None = None
    end: str | None = None
    status: Literal["found", "derived", "conflict", "not_found", "none", "set"]
    """found; derived (from its rows); conflict (its title and its columns disagree); not_found; none (its type has no
    period); set (by a person)."""
    source: str | None = None
    """Where it was read (title, footer, body, columns, rows, model), or person."""
    note: str | None = None
    """What the reading noted, or the reason a person gave."""


class TypeChange(BaseModel):
    """A person's change to the types a document's pages are read as, while the pages are read again, or when they
    could not be (engine/corrections.py). Gone once the reading is done."""

    state: Literal["reading", "failed"]
    types: list[str]
    """Every type the pages are to be read as after the change."""
    job_id: str


class LogicalDocument(BaseModel):
    """One logical document: a file and a page range (F-08)."""

    id: str
    case_id: str
    file_id: str
    page_from: int
    page_to: int
    pages: list[PageInfo]
    grade: Grade
    classification: Classification | None
    status: DocStatus
    instance_key: str | None = None
    party_id: str | None = None
    version_of: str | None = None
    duplicate_of: str | None = None
    label_mismatch: bool = False
    config_version: str | None = None
    period: DocumentPeriod | None = None
    type_change: TypeChange | None = None


FieldMethod = Literal["deterministic", "model", "manual", "person"]
FieldStatus = Literal["accepted", "in_review", "corrected", "missing", "rejected"]
Scalar = str | float | int | bool | None


class FieldValue(BaseModel):
    """One extracted value with its evidence and confidence (F-15, F-17)."""

    id: str
    case_id: str
    document_id: str
    field: str
    """Dictionary field name; table cells use "<table>[<row>].<column>"."""
    value: Scalar
    raw: str | None = None
    evidence: Evidence | None = None
    method: FieldMethod
    confidence: float | None = None
    confidence_components: dict[str, float] = Field(default_factory=dict)
    status: FieldStatus
    missing_reason: str | None = None
    corrected_value: Scalar = None
    origin: Literal["configured", "named", "discovered", "gap", "leftover", "sweep"] = "configured"
    """Where the field came from: the published type's schema, a field a person named for a case
    document type, or a field the model proposed for one (F-15.8; held for review, F-17.7); or a required
    field of the case found on this document's page after its own documents left it empty (Epic 6:
    leftover, sweep; held for review)."""
    label: str | None = None
    """The document's own label for a discovered field."""
    fills_gap: bool = False
    """A gap field (F-15.9) no other document of the appraisal gives: this document is its only source."""


class RejectionItem(BaseModel):
    """A file or document that did not pass intake, with the reason and the rule that raised it (read-only)."""

    kind: Literal["file", "document"]
    id: str
    document: str
    """The file name, with the page range for a document inside a file."""
    document_type: str | None = None
    status: str
    reason: str
    """What is wrong, in plain language."""
    request: str | None = None
    """What to ask for, when the reason code has a configured re-scan request."""
    rule: str | None = None
    """The reason code, or the review kind that raised it."""


class MessageRequest(BaseModel):
    """A customer message the case assistant asks the host to record for sending."""

    to: str
    subject: str
    body: str
    idempotency_key: str
    """The same key sent again returns the message already recorded; nothing is recorded twice."""


class OutboxMessage(BaseModel):
    """A customer message recorded for sending. Nothing leaves the bank until a delivery step is configured."""

    id: int
    case_id: str
    to: str
    subject: str
    body: str
    status: Literal["recorded"]
    created_at: str
    created_by: str


class CaseDocumentTypeField(BaseModel):
    name: str
    """Dictionary name (lower case, underscores)."""
    hint: str | None = None
    """What to look for, in a person's words; passed to the model."""


class CaseTypeMapping(BaseModel):
    """F-09.9: a case document type mapped to a checklist item. Recorded at once for an item that is
    not mandatory; for a mandatory one, proposed by the maker and confirmed or refused by a checker."""

    id: str
    item_id: str
    status: Literal["proposed", "confirmed", "refused"]
    reason: str | None = None
    proposed_by: str
    proposed_at: str
    decided_by: str | None = None
    decided_at: str | None = None


class NewCaseTypeMapping(BaseModel):
    item_id: str
    reason: str | None = None


class CaseDocumentType(BaseModel):
    """A document type a person made for one case (F-09.8): never offered to the classifier, never
    edited in place, satisfies no checklist item unless mapped (F-09.9)."""

    id: str
    case_id: str
    name: str
    description: str | None = None
    fields: list[CaseDocumentTypeField] = Field(default_factory=list)
    """Empty: the model proposes the fields (F-15.8)."""
    replaces: str | None = None
    made_by: str
    made_at: str
    mappings: list[CaseTypeMapping] = Field(default_factory=list)


class NewCaseDocumentType(BaseModel):
    name: str
    description: str | None = None
    fields: list[CaseDocumentTypeField] = Field(default_factory=list)
    replaces: str | None = None
    document_id: str | None = None
    """The document of this case the type is made on, when it is made from a Files row: its file's name is kept with
    the type saved for the product (F-09.11)."""


class UserDocumentType(BaseModel):
    """A document type saved for every appraisal of one product when it is made on an appraisal's Files page
    (F-09.11). Never offered to the classifier; a person assigns it, and the appraisal then has its own type made
    from it (F-09.8)."""

    id: str
    product: str
    name: str
    description: str | None = None
    made_from_file: str | None = None
    """The name of the file the type was first made from; empty when it was made without a document."""
    fields: list[CaseDocumentTypeField] = Field(default_factory=list)
    """Empty: the model proposes the fields (F-15.8)."""
    saved_at: str


class CaseDocumentTypeProposal(BaseModel):
    """F-09.10: case document types of one name across appraisals, for the Administrator to consider
    publishing. Counts only: no appraisal or borrower is named."""

    name: str
    description: str | None = None
    fields: list[CaseDocumentTypeField] = Field(default_factory=list)
    cases: int
    documents: int
    first_made: str
    last_made: str


class RecalculationTrigger(BaseModel):
    """The approved change to an extracted value that set a recalculation off."""

    field_value_id: str
    field: str
    label: str
    """The value as a reader names it: "Inventories, current year" for a statement cell."""
    document_id: str
    document: str
    """The document's type, as the Extractions tab heads it."""
    file_name: str | None = None
    from_value: str | None = None
    """What was in force before, as written."""
    to_value: str | None = None
    reason: str | None = None
    changed_by: str | None = None
    """The person who made the change (the maker)."""


class RecalculationChange(BaseModel):
    """One thing worked from the case's figures that read differently after the change."""

    area: Literal["figure", "norm", "check", "readiness", "authority"]
    key: str
    label: str
    kind: Literal["amount", "outcome", "percent", "text"]
    """How before and after are written: an amount in rupees, an outcome code (a policy norm's or a
    cross-check's), a percentage, or words."""
    before: float | str | None = None
    after: float | str | None = None
    detail_before: str | None = None
    """For a norm, its figure as written ("1.42x"); otherwise absent."""
    detail_after: str | None = None


class Recalculation(BaseModel):
    """A recalculation of the case after an approved change on the Extractions tab: what was changed, by whom,
    and every figure, norm, cross-check, readiness and authority that moved as a result. Kept in the decision log."""

    id: str
    case_id: str
    at: str
    approved_by: str
    trigger: RecalculationTrigger
    changes: list[RecalculationChange] = Field(default_factory=list)

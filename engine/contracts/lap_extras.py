"""Loan against property, the intake extras: a pasted RM message that pre-fills the form (L-02.1), a form
saved as a draft before the case exists (L-02.4), the indicative eligibility from declared values
(L-05, L-23) and the document types a person may assign by hand (TC-L14)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .intake import ProposedStatus, Span, StrippedSpan
from .lap import FormValue, LapRow

# --- A pasted message pre-fills the form (L-02.1) ---

MESSAGE_MAX_CHARS = 20_000


class LapPrefillRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MESSAGE_MAX_CHARS)


class LapPrefillCandidate(BaseModel):
    value: FormValue
    span: Span


class LapProposedValue(BaseModel):
    """One value the message proposes for a field of the form, with where it was read. Nothing is stored:
    the person reviews and applies it. `unclear` carries no value, only the candidates."""

    section: Literal["loan", "applicants", "properties"]
    row: int = Field(ge=0)
    """The row of a repeating section (0 is the first applicant, the first property); 0 for the loan."""
    field: str
    value: FormValue = None
    status: ProposedStatus
    span: Span | None = None
    candidates: list[LapPrefillCandidate] = Field(default_factory=list)
    note: str | None = None


class LapPrefill(BaseModel):
    text_sha256: str
    values: list[LapProposedValue]
    stripped: list[StrippedSpan]


# --- Drafts (L-02.4) ---

DRAFT_MAX_BYTES = 64_000


class LapDraftBody(BaseModel):
    """The form as typed, not yet a case: the values of each section, the rows' keys, and the paths of
    the values taken from a pasted message (so they stay marked). No files."""

    title: str | None = Field(default=None, max_length=120)
    loan: dict[str, FormValue] = Field(default_factory=dict)
    applicants: list[LapRow] = Field(default_factory=list)
    properties: list[LapRow] = Field(default_factory=list)
    message_fields: list[str] = Field(default_factory=list)


class LapDraft(LapDraftBody):
    id: str
    title: str
    """What the list shows: the one given, else the main applicant's name, else the date."""
    created_at: str
    updated_at: str


class LapDraftSummary(BaseModel):
    id: str
    title: str
    amount_inr: int | None = None
    updated_at: str


# --- Indicative eligibility (L-05, L-23) ---

LimitId = Literal["requested", "foir", "ltv", "loan_to_income", "product"]
MissingId = Literal["income", "property_value", "tenor"]


class EligibilityLimit(BaseModel):
    id: LimitId
    limit_inr: int | None
    """None when the limit cannot be worked out from what was declared (see `missing`)."""
    missing: list[MissingId] = Field(default_factory=list)
    detail: dict[str, float | int | str] = Field(default_factory=dict)
    """The numbers the limit rests on, for the screen to show (caps, income, value, EMI per lakh)."""


class IndicativeEligibility(BaseModel):
    """What the declared values allow. Never an approval or a decline; never part of the CAM."""

    case_id: str
    requested_inr: int
    eligible_inr: int
    """The lowest limit that could be worked out, the request included."""
    binding: LimitId
    shortfall_inr: int
    """What the request exceeds the other limits by; 0 when the request is within them."""
    headroom_inr: int
    """What the other limits allow beyond the request; 0 when the request exceeds them."""
    below_product_minimum: bool
    limits: list[EligibilityLimit]
    roi_pct: float
    """The rate used to turn a monthly instalment into a loan: for computation, not a price."""
    tenor_months: int
    emi_per_lakh_inr: int
    foir_pct: float | None = None
    """The instalment-to-income cap used, when income was declared."""
    complete: bool
    """Whether every limit could be worked out from declared values."""


# --- Document types assignable by hand (TC-L14) ---


class LapDocumentType(BaseModel):
    """A document type the loan against property checklist names that is not published yet."""

    id: str
    name: str

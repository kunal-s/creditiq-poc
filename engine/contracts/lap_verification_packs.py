"""Loan against property: the pack for a verification (L-15.3): what is sent to the agency, its list of documents and
the contacts, masked. Nothing is sent from here."""

from __future__ import annotations

from pydantic import BaseModel


class LapPackDocument(BaseModel):
    file_name: str
    page_from: int
    page_to: int
    types: list[str]
    reasons: list[str] = []
    """Terminology keys: why a document was chosen (risk containment)."""


class LapPackFact(BaseModel):
    label: str
    value: str


class LapVerificationPack(BaseModel):
    case_id: str
    task_id: str
    kind: str
    kind_label: str
    """The kind's words."""
    scope_label: str | None = None
    facts: list[LapPackFact]
    """What the agency is told about the loan and the property or applicant."""
    contacts: list[LapPackFact]
    """Identifiers and contact details of the people concerned, masked."""
    documents: list[LapPackDocument]
    provisional: bool = False
    """The rules that chose the documents are provisional."""

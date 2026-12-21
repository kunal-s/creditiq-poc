"""What the case's documents print that no field and no table claimed (Story 6.4), as the assistant reads it
(Story 6.5), and each document's as read, folded under it on Extracted data."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class AdditionalInformation(BaseModel):
    document_id: str
    document: str
    """The document's type name and file."""
    document_type: str
    page: int
    kind: Literal["pair", "table"]
    label: str
    """The printed label, or the table's description."""
    value: str
    """The printed value(s), or the table's rows as "label: values" separated by semicolons."""


class ExtraPair(BaseModel):
    label: str
    values: list[str]
    page: int


class ExtraTable(BaseModel):
    page: int
    description: str | None
    """The heading printed above it, its column headings, or the model's one line; null when none was found."""
    columns: list[str]
    rows: list[list[str]]
    """Each row as printed: its label first, then its values."""


class DocumentExtra(BaseModel):
    """One document's extra data as it was read: shown, folded, under the document on Extracted data."""

    document_id: str
    pairs: list[ExtraPair]
    tables: list[ExtraTable]

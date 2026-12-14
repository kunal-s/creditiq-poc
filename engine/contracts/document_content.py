"""One document's content as the case assistant reads it (GET /api/cases/{id}/documents/{document_id}/content): what
the document is, or that it is not identified; its fields, extra data and figures, each with its page and whether it is
confirmed; and its page text, from the document service's own page store. Read-only; no check uses it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ContentStatus = Literal["confirmed", "not_confirmed"]
"""confirmed: a field the engine accepted or a person corrected, on an identified document. not_confirmed: a field still
waiting for review, anything on a document that is not identified, and what no review covers (extra data, page text)."""


class ContentField(BaseModel):
    """One field of the document, or one row of one of its tables (`table` set), with the page it was read from."""

    field: str
    """The dictionary name, or the table and row ("balance_sheet[3]")."""
    table: str | None = None
    label: str
    value: str
    """As the document prints it; a table row's cells as "column: value" separated by semicolons."""
    page: int | None = None
    """The page in the file, as in Evidence."""
    line: str | None = None
    """The printed line it was read from, when known."""
    status: ContentStatus


class ContentPair(BaseModel):
    """A label-and-value line the document prints that no field claimed (extra data)."""

    label: str
    value: str
    page: int
    status: ContentStatus = "not_confirmed"


class ContentTable(BaseModel):
    """A small table the document prints that no field claimed (extra data)."""

    page: int
    description: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    status: ContentStatus = "not_confirmed"


class ContentPage(BaseModel):
    page: int
    text: str


class FigureCell(BaseModel):
    """One statement line for one year: the year, the amount in rupees, as printed, and where."""

    period: str
    """The year this cell is for: its column's label, carried on the cell so it is never read against another year."""
    value: int | float | None = None
    """Rupees; a whole amount is an integer, so it reads as the document's own figure does."""
    printed: str | None = None
    page: int | None = None
    line: str | None = None
    status: ContentStatus = "not_confirmed"
    note: str | None = None
    """How the amount was reached when the document prints none for it: a section total (current liabilities) added
    by the engine from the parts read, naming them; such an amount is never confirmed."""


class FigureRow(BaseModel):
    key: str
    """The statement line (config/statements.yaml), for example current_assets."""
    label: str
    """The line's label; "(added from its parts)" follows it when a year's amount is a total the engine added up."""
    cells: list[FigureCell]
    """One per column, in the columns' order (oldest first)."""


class FigureColumn(BaseModel):
    key: str
    label: str
    """The year, for example "FY 2025-26", or "Current year" and "Previous year" where the year is not known."""


class DocumentFigures(BaseModel):
    """The document's financial figures as statement lines by year, shaped like the spread (rows of lines, one cell per
    column), so the assistant works a ratio out from them the way it does from the spread."""

    source: Literal["statement", "page_text", "none"]
    """statement: the statement tables read from an identified document; page_text: lines matched in the page text
    (a document that is not identified, or whose tables gave none); none: no figures."""
    columns: list[FigureColumn] = Field(default_factory=list)
    rows: list[FigureRow] = Field(default_factory=list)


class MonthFlow(BaseModel):
    """One calendar month of a bank statement's entries, added up by the engine from the document's own rows."""

    month: str
    """YYYY-MM."""
    label: str
    """The month as the screens name it, for example "Apr 2025"."""
    credits: float
    """The sum of the month's credit entries, in rupees."""
    credit_count: int
    debits: float
    """The sum of the month's debit entries, in rupees."""
    debit_count: int
    closing_balance: float | None = None
    """The balance printed on the month's last entry (in the statement's own order); None when no entry prints one."""
    closing_date: str | None = None
    """The date of that entry (ISO)."""
    closing_page: int | None = None
    first_page: int | None = None
    last_page: int | None = None
    """The pages the month's entries are printed on, first to last."""
    returned_cheques: int | None = None
    """The month's entries the transaction labels file as a cheque returned unpaid, counted as the bank conduct
    analysis counts them; None when the reader may not see that analysis (output.read, with the assessment open)."""
    status: ContentStatus
    """confirmed: every cell of the month's entries was accepted or corrected on an identified statement."""


class DocumentMonths(BaseModel):
    """A bank statement's entries month by month, oldest first. Only a bank statement has them."""

    source: Literal["transactions", "none"] = "none"
    """transactions: added up from the statement's transaction rows; none: not a bank statement, or no dated entry."""
    rows: list[MonthFlow] = Field(default_factory=list)
    undated: int = 0
    """Entries left out of every month because they print no date."""


class DocumentContent(BaseModel):
    case_id: str
    document_id: str
    document: str
    """The document's type names and file, for example "Audited financial statements (afs_fy26.pdf)"."""
    identified: bool
    """False: no type was recognised and none assigned."""
    types: list[str]
    type_names: list[str]
    file_id: str
    file_name: str
    page_from: int
    page_to: int
    status: str
    fields: list[ContentField]
    pairs: list[ContentPair]
    tables: list[ContentTable]
    figures: DocumentFigures
    months: DocumentMonths = Field(default_factory=DocumentMonths)
    """A bank statement's credits, debits and closing balance month by month (source none for any other document)."""
    pages: list[ContentPage]
    page_text: Literal["complete", "cut", "none", "unavailable"]
    """complete: the text of every page; cut: pages or characters beyond the configured limits (config/app.yaml
    `document_content`) were left out; none: the document service has no text for these pages; unavailable: it could
    not be reached."""

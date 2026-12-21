"""Loan against property: the document types a person may assign by hand that the document types do not hold
yet (config/checklist_taxonomy.yaml `lap.pending_document_types`; L-07, TC-L14).

The service that reads documents recognises only published types, so a document marked as one of these is
not read again: the person's word is the document's type, and the checklist counts it. Recognising them
automatically comes when they are published.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..cases import get_case
from ..configstore import reader
from ..contracts.lap_extras import LapDocumentType
from . import PRODUCT


def pending_types(root: Path) -> list[LapDocumentType]:
    """The pending types of the published checklist, in its order; none when no LAP checklist is published."""
    lap = reader.load_checklist_taxonomy(root).lap
    return [LapDocumentType(id=p.id, name=p.name) for p in (lap.pending_document_types if lap else [])]


def assignable_ids(conn: sqlite3.Connection, root: Path, case_id: str) -> set[str]:
    """The types a document of this case may be assigned beyond the published ones: the pending types for
    a loan against property case, none for any other."""
    case = get_case(conn, case_id)
    if case is None or case.product != PRODUCT:
        return set()
    published = {t.id for t in reader.load_document_types(root).types}
    return {t.id for t in pending_types(root)} - published

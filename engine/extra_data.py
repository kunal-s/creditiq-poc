"""The case's additional information (Story 6.5): each document's extra data (Story 6.4) as items read through the API,
in upload order then page order; and each document's as it was read, for Extracted data (`by_document`). Read-only;
no check uses it."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .configstore import reader
from .contracts.extra import AdditionalInformation, DocumentExtra, ExtraPair, ExtraTable

ROW_CHARS = 1500


def build(conn: sqlite3.Connection, root: Path, case_id: str, document_type: str | None = None) -> list[AdditionalInformation]:
    from .pipeline import effective_types

    names = {t.id: t.name for t in reader.load_document_types(root).types}
    out: list[AdditionalInformation] = []
    for row in conn.execute(
        """SELECT d.*, f.original_name FROM documents d JOIN files f ON f.id = d.file_id
           WHERE d.case_id = ? AND d.extra IS NOT NULL AND d.status NOT IN ('superseded', 'rejected')
           ORDER BY f.uploaded_at, f.rowid, d.page_from, d.id""", (case_id,)):
        types = effective_types(row)
        tid = types[0] if types else "unclassified"
        if document_type and document_type != tid:
            continue
        label = " + ".join(names.get(t, t.replace("_", " ")) for t in types) or "Unplaced pages"
        doc = f"{label} ({row['original_name']})"
        extra = json.loads(row["extra"])
        items = [(p["page"], "pair", p["label"], " | ".join(p["values"])) for p in extra.get("pairs") or []]
        for t in extra.get("tables") or []:
            rows = "; ".join(f"{r[0]}: {' | '.join(r[1:])}" for r in t["rows"])
            head = f"[{' | '.join(t['columns'])}] " if t.get("columns") else ""
            items.append((t["page"], "table", t.get("description") or "Table", (head + rows)[:ROW_CHARS]))
        for page, kind, lab, value in sorted(items, key=lambda x: x[0]):
            out.append(AdditionalInformation(document_id=row["id"], document=doc, document_type=tid, page=page, kind=kind,
                                             label=lab, value=value))
    return out


def by_document(conn: sqlite3.Connection, case_id: str) -> list[DocumentExtra]:
    """Each live document's extra data as read: its pairs, then its tables, each in page order."""
    out: list[DocumentExtra] = []
    for row in conn.execute(
        """SELECT d.id, d.extra FROM documents d JOIN files f ON f.id = d.file_id
           WHERE d.case_id = ? AND d.extra IS NOT NULL AND d.status NOT IN ('superseded', 'rejected')
           ORDER BY f.uploaded_at, f.rowid, d.page_from, d.id""", (case_id,)):
        extra = json.loads(row["extra"])
        pairs = [ExtraPair(label=p["label"], values=list(p["values"]), page=p["page"]) for p in extra.get("pairs") or []]
        tables = [ExtraTable(page=t["page"], description=t.get("description"), columns=list(t.get("columns") or []),
                             rows=[list(r) for r in t["rows"]]) for t in extra.get("tables") or []]
        if pairs or tables:
            out.append(DocumentExtra(document_id=row["id"], pairs=sorted(pairs, key=lambda p: p.page),
                                     tables=sorted(tables, key=lambda t: t.page)))
    return out

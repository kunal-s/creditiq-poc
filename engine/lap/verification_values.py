"""Loan against property: what a verification's report says (L-15.5).

The values of a linked document that the configuration shows (config/lap_verifications.yaml `report.show` and
`report.related`), each with the page it was read from and whether a person has still to confirm it, and the
outcome read from the report's own words (`report.read`). A person's correction wins over the read value, as
everywhere. Nothing here writes; the outcome is stored by verification_auto.py.
Read-only toward the configuration: never imports the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass

from ..contracts.lap_verifications import (
    LapOutcomeEvidence,
    LapReportDocument,
    LapReportTable,
    LapReportValue,
    LapVerificationReport,
)
from ..pipeline import effective_types
from .verification_config import (
    COLUMN_PREFIX,
    FIELD_PREFIX,
    RELATED_PREFIX,
    TABLE_PREFIX,
    Kind,
    Show,
    VerificationConfig,
)

AWAITING = "in_review"
_CELL = re.compile(r"^(\w+)\[(\d+)\]\.(\w+)$")
_ITEM = re.compile(r"^(\w+)\[(\d+)\]$")


@dataclass(frozen=True)
class Value:
    value: object
    page: int | None
    awaiting: bool
    corrected: bool


def read_document(conn: sqlite3.Connection, document_id: str) -> dict[str, Value]:
    """Every value of a document by field name, as it is in force: a person's correction over the read value."""
    out: dict[str, Value] = {}
    rows = conn.execute(
        """SELECT field, value, corrected_value, status,
                  CASE WHEN evidence IS NULL OR evidence = '' THEN NULL ELSE json_extract(evidence, '$.page') END AS page
           FROM field_values WHERE document_id = ?""", (document_id,)).fetchall()
    for r in rows:
        corrected = r["status"] == "corrected" and r["corrected_value"] is not None
        raw = r["corrected_value"] if corrected else r["value"]
        value = json.loads(raw) if raw is not None else None
        out[r["field"]] = Value(value, r["page"], r["status"] == AWAITING, corrected)
    return out


def _joined(values: dict[str, Value], name: str) -> Value | None:
    """A field's value; a field with several entries (owners) joined, in order."""
    found = values.get(name)
    if found is not None and found.value not in (None, ""):
        return found
    items = sorted(((int(m[2]), v) for k, v in values.items() if (m := _ITEM.match(k)) and m[1] == name
                    and v.value not in (None, "")), key=lambda p: p[0])
    if not items:
        return None
    return Value(", ".join(str(v.value) for _, v in items), items[0][1].page,
                 any(v.awaiting for _, v in items), any(v.corrected for _, v in items))


def said(values: dict[str, Value], name: str) -> str:
    found = _joined(values, name)
    return str(found.value).strip() if found and found.value is not None else ""


def _scalar(value: object) -> str | float | int | None:
    if value is None or value == "":
        return None
    return value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else str(value)


def _fields(show: Show, document_id: str, values: dict[str, Value]) -> list[LapReportValue]:
    out = []
    for f in show.fields:
        found = _joined(values, f.field)
        if found is None and f.optional:
            continue
        out.append(LapReportValue(
            field=f.field, label=FIELD_PREFIX + f.field, format=f.format, document_id=document_id,
            value=_scalar(found.value) if found else None, page=found.page if found else None,
            awaiting_review=bool(found and found.awaiting), corrected=bool(found and found.corrected)))
    return out


def _tables(show: Show, document_id: str, values: dict[str, Value]) -> list[LapReportTable]:
    out = []
    for spec in show.tables:
        rows: dict[int, dict[str, Value]] = {}
        for name, value in values.items():
            m = _CELL.match(name)
            if m and m[1] == spec.table:
                rows.setdefault(int(m[2]), {})[m[3]] = value
        ordered = [rows[i] for i in sorted(rows)]
        out.append(LapReportTable(
            table=spec.table, label=TABLE_PREFIX + spec.table, columns=[COLUMN_PREFIX + c for c in spec.columns],
            column_ids=list(spec.columns),
            rows=[[_scalar(r[c].value) if c in r else None for c in spec.columns] for r in ordered],
            pages=[next((c.page for c in r.values() if c.page is not None), None) for r in ordered],
            document_id=document_id, awaiting_review=any(c.awaiting for r in ordered for c in r.values())))
    return out


def _document(conn: sqlite3.Connection, document_id: str, show: Show, type_id: str,
              label: str | None = None) -> LapReportDocument:
    values = read_document(conn, document_id)
    return LapReportDocument(document_id=document_id, type=type_id, label=label,
                             values=_fields(show, document_id, values), tables=_tables(show, document_id, values))


def _case_documents(conn: sqlite3.Connection, case_id: str) -> list[tuple[str, list[str]]]:
    rows = conn.execute(
        "SELECT d.* FROM documents d JOIN files f ON f.id = d.file_id WHERE d.case_id = ? AND d.status NOT IN "
        "('duplicate', 'superseded') ORDER BY f.uploaded_at, d.created_at, d.id", (case_id,)).fetchall()
    return [(r["id"], effective_types(r)) for r in rows]


def report_view(conn: sqlite3.Connection, kind: Kind, case_id: str, document_id: str | None) -> LapVerificationReport | None:
    """What the task's linked report says, with the case's related documents beside it; None when the kind shows
    nothing of its report or no report is linked."""
    if document_id is None or kind.report is None or kind.report.show is None:
        return None
    exists = conn.execute("SELECT 1 FROM documents WHERE id = ? AND case_id = ?", (document_id, case_id)).fetchone()
    if exists is None:
        return None
    types = next((t for d, t in _case_documents(conn, case_id) if d == document_id), kind.report.types)
    primary = _document(conn, document_id, kind.report.show, (types or kind.report.types)[0])
    documents = _case_documents(conn, case_id)
    related, missing = [], []
    for spec in kind.report.related:
        found = [d for d, t in documents if set(t) & set(spec.types)]
        missing += [RELATED_PREFIX + spec.types[0]] if not found else []
        related += [_document(conn, d, spec, spec.types[0], RELATED_PREFIX + spec.types[0]) for d in found]
    return LapVerificationReport(primary=primary, related=related, related_missing=missing)


def outcome_from_report(conn: sqlite3.Connection, config: VerificationConfig, kind_id: str,
                        document_id: str) -> tuple[str, LapOutcomeEvidence] | None:
    """The outcome the document's own words mean, with what it was read from; None when it says nothing the
    configuration reads as an outcome. A value awaiting review is read, and marked."""
    kind = config.kind(kind_id)
    read = kind.report.read if kind and kind.report else None
    if read is None:
        return None
    found = _joined(read_document(conn, document_id), read.field)
    if found is None:
        return None
    outcome = read.outcome_of(str(found.value))
    if outcome is None:
        return None
    return outcome, LapOutcomeEvidence(field=read.field, label=FIELD_PREFIX + read.field, value=str(found.value),
                                       document_id=document_id, page=found.page, awaiting_review=found.awaiting)

"""Read models for the case screens, straight from the store (AD-3).

Writers land with their features (Wave 1 onward); these reads are the
contract the screens build against, so they return real, possibly empty,
data from the first day.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from . import completeness
from .contracts.ingest import IngestIntegrityFigure, IngestIntegrityFinding
from .util import printed_row_line
from .contracts import (
    CaseDetail,
    Classification,
    Evidence,
    FieldValue,
    FigureEdit,
    FigureEditAttachment,
    FileRecord,
    Finding,
    FindingSide,
    LogicalDocument,
    PageInfo,
    QueryItem,
    Readiness,
    ReviewItem,
)
from .contracts.documents import DocumentPeriod

#: The files a person has taken off the case: kept for the audit trail, shown nowhere.
_REMOVED = "(SELECT id FROM files WHERE case_id = ? AND status = 'removed')"


def _json(text: str | None):
    return None if text is None else json.loads(text)


def files(conn: sqlite3.Connection, case_id: str, root: Path | None = None) -> list[FileRecord]:
    """The case's files. With the data root, each carries its integrity status against the
    published configuration (F-07A) and a person's latest conclusion on it."""
    from . import integrity_review, integrity_status

    checks = integrity_status.configured_checks(root) if root else {}
    score = integrity_status.score_settings(root) if root else None
    reviews = integrity_review.latest(conn, case_id)
    out = []
    for row in conn.execute(
        "SELECT * FROM files WHERE case_id = ? AND status <> 'removed' ORDER BY uploaded_at, rowid", (case_id,)
    ):
        found = [IngestIntegrityFinding(**f) for f in _json(row["integrity"]) or []]
        out.append(FileRecord(**{**{k: row[k] for k in row.keys() if k != "integrity_figures"},
                                 "integrity": found,
                                 "integrity_facts": _json(row["integrity_facts"]),
                                 "integrity_status": integrity_status.assess(row, found, checks, score),
                                 "integrity_review": reviews.get(row["id"])}))
    return out


def file_figures(conn: sqlite3.Connection, case_id: str, file_id: str) -> list[IngestIntegrityFigure] | None:
    """Every figure the page checks read in a file (F-07A); None when no such file."""
    row = conn.execute("SELECT integrity_figures FROM files WHERE id = ? AND case_id = ?", (file_id, case_id)).fetchone()
    if row is None:
        return None
    return [IngestIntegrityFigure(**f) for f in _json(row["integrity_figures"]) or []]


def documents(conn: sqlite3.Connection, case_id: str) -> list[LogicalDocument]:
    """A person's type assignment (F-09.5) is shown as the classification at
    exit tier "person"; the machine's signals and candidates are kept."""
    # A removed file's documents are out of the case (uploads.remove_file).
    rows = conn.execute(
        f"SELECT * FROM documents WHERE case_id = ? AND file_id NOT IN {_REMOVED} ORDER BY file_id, page_from",
        (case_id, case_id),
    )
    from .corrections import type_changes

    changes = type_changes(conn, case_id)
    out = []
    for row in rows:
        d = dict(row)
        d["type_change"] = changes.get(d["id"])
        d["pages"] = [PageInfo(**p) for p in json.loads(d["pages"])]
        classification = json.loads(d["classification"]) if d["classification"] else None
        if d.get("assigned_types"):
            classification = {
                **(classification or {"signals": [], "candidates": []}),
                "types": json.loads(d["assigned_types"]),
                "exit_tier": "person",
                "confidence": 1.0,
            }
        d["classification"] = Classification(**classification) if classification else None
        d["label_mismatch"] = bool(d["label_mismatch"])
        period = json.loads(d["period"]) if d.get("period") else None
        d["period"] = DocumentPeriod(
            start=(period.get("range") or {}).get("start"), end=(period.get("range") or {}).get("end"),
            status=period["status"], source=period.get("source"), note=period.get("reason") or period.get("note"),
        ) if period and period.get("status") else None
        out.append(LogicalDocument(**d))
    return out


def field_values(conn: sqlite3.Connection, case_id: str, document_id: str | None = None) -> list[FieldValue]:
    if document_id:
        rows = conn.execute(
            "SELECT * FROM field_values WHERE case_id = ? AND document_id = ? ORDER BY field", (case_id, document_id)
        )
    else:
        rows = conn.execute(
            f"""SELECT * FROM field_values WHERE case_id = ? AND document_id NOT IN
                (SELECT id FROM documents WHERE file_id IN {_REMOVED}) ORDER BY document_id, field""",
            (case_id, case_id),
        )
    out = []
    for row in rows:
        d = dict(row)
        d["value"] = _json(d["value"])
        d["corrected_value"] = _json(d["corrected_value"])
        d["evidence"] = Evidence(**json.loads(d["evidence"])) if d["evidence"] else None
        d["confidence_components"] = json.loads(d["confidence_components"])
        out.append(FieldValue(**d))
    _row_lines(out)
    gaps = [f for f in out if f.origin == "gap" and f.status != "missing"]
    if gaps:
        given = _given_elsewhere(conn, case_id)
        for f in gaps:
            f.fills_gap = not (given.get(f.field, set()) - {f.document_id})
    return out


def _given_elsewhere(conn: sqlite3.Connection, case_id: str) -> dict[str, set[str]]:
    """F-15.9: for each gap field, the documents of the appraisal that give it, read as the identity
    facts read it (engine/facts.py): the entity's PAN, GSTIN and CIN, and any of the legal-name fields;
    a person's own documents (KYC) do not give the entity's."""
    from .facts import CIN_FIELDS, GSTIN_FIELDS, NAME_FIELDS, PAN_FIELDS, PERSON_DOCS
    from .pipeline import effective_types

    names = {**{n: "pan" for n in PAN_FIELDS}, **{n: "gstin" for n in GSTIN_FIELDS}, **{n: "cin" for n in CIN_FIELDS},
             **{n: "legal_name" for n in NAME_FIELDS}}
    rows = conn.execute(
        f"""SELECT fv.field, fv.document_id, d.assigned_types, d.classification FROM field_values fv
            JOIN documents d ON d.id = fv.document_id
            WHERE fv.case_id = ? AND fv.status NOT IN ('missing', 'rejected') AND fv.value IS NOT NULL
              AND fv.value NOT IN ('null', '""') AND d.status NOT IN ('duplicate', 'superseded')
              AND d.file_id NOT IN {_REMOVED} AND fv.field IN ({", ".join("?" * len(names))})""",
        (case_id, case_id, *names),
    )
    out: dict[str, set[str]] = {}
    for r in rows:
        if set(effective_types(r)) & PERSON_DOCS:
            continue
        out.setdefault(names[r["field"]], set()).add(r["document_id"])
    return out


_CELL = re.compile(r"^(\w+\[\d+\])\.(\w+)$")


def _row_lines(values: list[FieldValue]) -> None:
    """A table cell read before the service returned each row's printed line gets the line rebuilt from its row."""
    rows: dict[tuple[str, str], list[tuple[str, FieldValue]]] = {}
    for v in values:
        m = _CELL.match(v.field)
        if m and v.evidence is not None and not v.evidence.line:
            rows.setdefault((v.document_id, m[1]), []).append((m[2], v))
    for cells in rows.values():
        line = printed_row_line([(c, v.raw if v.raw not in (None, "") else v.value) for c, v in cells
                                 if v.status != "missing"])
        for _, v in cells:
            v.evidence.line = line


def findings(conn: sqlite3.Connection, case_id: str) -> list[Finding]:
    rows = conn.execute(
        """SELECT * FROM findings WHERE case_id = ? ORDER BY
           CASE outcome WHEN 'fail' THEN 0 WHEN 'incomplete' THEN 1 WHEN 'pass' THEN 2 ELSE 3 END,
           CASE severity WHEN 'serious' THEN 0 WHEN 'moderate' THEN 1 ELSE 2 END, blocking DESC, rule_id, title""",
        (case_id,),
    )
    out = []
    for row in rows:
        d = dict(row)
        d["blocking"] = bool(d["blocking"])
        d["sides"] = [FindingSide(**s) for s in json.loads(d["sides"])]
        d["detail"] = json.loads(d["detail"]) if d.get("detail") else None
        d["missing"] = json.loads(d.get("missing") or "[]")
        card = json.loads(d.pop("card", None) or "{}")
        out.append(Finding(**d, **card))
    return out


def query_items(conn: sqlite3.Connection, case_id: str) -> list[QueryItem]:
    rows = conn.execute(
        """SELECT * FROM query_items WHERE case_id = ?
           ORDER BY CASE grp WHEN 'documents_needed' THEN 0 WHEN 'documents_to_redo' THEN 1 ELSE 2 END,
                    resolved, rowid""",
        (case_id,),
    )
    out = []
    for row in rows:
        d = dict(row)
        d["group"] = d.pop("grp")
        d["evidence"] = [Evidence(**e) for e in json.loads(d["evidence"])]
        # 2 is "no longer needed" (engine/queries.NO_LONGER_NEEDED): done with, but not because it was met.
        d["no_longer_needed"] = d["resolved"] == 2
        d["resolved"] = bool(d["resolved"])
        out.append(QueryItem(**d))
    return out


def review_items(conn: sqlite3.Connection, *, case_id: str | None = None, open_only: bool = True) -> list[ReviewItem]:
    sql = "SELECT * FROM review_items WHERE 1 = 1"
    args: list = []
    if case_id:
        sql += " AND case_id = ?"
        args.append(case_id)
    if open_only:
        sql += " AND status = 'open'"
    sql += " ORDER BY created_at"
    return [review_item(row) for row in conn.execute(sql, args)]


def review_item(row: sqlite3.Row) -> ReviewItem:
    d = dict(row)
    detail = json.loads(d.get("detail") or "{}")
    edit = None
    if d["kind"] == "manual_entry" and detail.get("field_value_id"):
        a = detail.get("attachment")
        edit = FigureEdit(
            field_value_id=detail["field_value_id"], document_id=detail["document_id"], field=detail["field"],
            from_value=detail.get("from"), to_value=detail.get("to"), reason=detail.get("reason") or "",
            maker_name=detail.get("maker_name") or "", at=detail.get("at") or d["created_at"],
            attachment=FigureEditAttachment(name=a["name"], size=a["size"], content_type=a["content_type"])
            if a else None,
        )
    return ReviewItem(**d, escalated=bool(detail.get("escalation")), edit=edit)


def readiness(conn: sqlite3.Connection, data_root: Path, case: CaseDetail) -> Readiness:
    """F-12 and F-13: the checklist for the case's constitution and
    attributes, each item with its status and specific deficiency, and the
    weighted readiness against the configured gate (engine/completeness.py).
    While the constitution is unknown the checklist is provisional and holds
    only the items every constitution needs (F-12.3)."""
    result, _ = completeness.evaluate(conn, data_root, case)
    return result

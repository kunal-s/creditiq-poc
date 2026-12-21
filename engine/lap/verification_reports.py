"""Loan against property: which documents on a case answer a verification task (L-15.4).

A report received for a task is uploaded to the case and classified like any document; this offers it for the
task whose kind it answers (config/lap_verifications.yaml `report`): a document of the kind's type, narrowed
where the report says what it is about:

- `kind_field` holds the words (a residence or an office report), when the report says; one that does not
  say is offered for both;
- `name_field` names the applicant (offered only for that applicant); one naming no one is offered for all;
- `place_field` holds the address (offered only for the property whose PIN code or city it holds).

Offering links nothing: a person links the document with the task's update, which is recorded (verifications.py).
Read-only; never the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import re
import sqlite3

from ..contracts import FormValue, LapApplicant, LapCaseDetail, LapProperty
from ..parties import field_map
from ..pipeline import effective_types
from .labels import text
from .verification_config import Kind, Report, VerificationConfig

HONORIFICS = frozenset({"dr", "mr", "mrs", "ms", "shri", "sri", "smt", "kum", "m/s"})


def _words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", name.casefold()) if w not in HONORIFICS}


def same_person(read: str, declared: str) -> bool:
    """One name's words are all among the other's ("Meera Joshi" and "Meera S. Joshi")."""
    a, b = _words(read), _words(declared)
    return bool(a and b) and (a <= b or b <= a)


class _Doc:
    def __init__(self, row: sqlite3.Row, types: list[str], fields: dict[str, tuple[object, int | None]]) -> None:
        self.id = row["id"]
        self.types = types
        self.fields = fields

    def said(self, name: str | None) -> str:
        found = self.fields.get(name) if name else None
        return str(found[0]).strip() if found and found[0] not in (None, "") else ""


def _kind_fits(report: Report, doc: _Doc) -> bool:
    said = doc.said(report.kind_field)
    return not said or str(report.contains).casefold() in said.casefold()


def _person_fits(report: Report, doc: _Doc, applicant: LapApplicant) -> bool:
    said = doc.said(report.name_field)
    return not said or same_person(said, applicant.name)


def _place_fits(report: Report, doc: _Doc, values: dict[str, FormValue]) -> bool:
    said = doc.said(report.place_field).casefold()
    marks = [m.casefold() for m in (text(values.get("pin")), text(values.get("city"))) if m]
    return not said or not marks or any(m in said for m in marks)


def _documents(conn: sqlite3.Connection, case_id: str) -> list[_Doc]:
    rows = conn.execute("SELECT d.* FROM documents d WHERE d.case_id = ? AND d.status NOT IN ('duplicate', "
                        "'superseded') ORDER BY d.created_at, d.id", (case_id,)).fetchall()
    docs = [_Doc(r, effective_types(r), {}) for r in rows]
    return [_Doc(r, d.types, field_map(conn, r["id"])) for r, d in zip(rows, docs, strict=True) if d.types]


def _fits(kind: Kind, doc: _Doc, scope: str, detail: LapCaseDetail) -> bool:
    report = kind.report
    if report is None or not set(report.types) & set(doc.types) or not _kind_fits(report, doc):
        return False
    if kind.scope == "applicant":
        applicant = next((a for a in detail.applicants if a.key == scope), None)
        return applicant is None or _person_fits(report, doc, applicant)
    if kind.scope == "property":
        place: LapProperty | None = next((p for p in detail.properties if p.key == scope), None)
        return place is None or _place_fits(report, doc, place.values)
    return True


def offered(conn: sqlite3.Connection, config: VerificationConfig, detail: LapCaseDetail,
            tasks: list[tuple[str, str, str]]) -> dict[str, list[str]]:
    """For each (task id, kind id, scope), the ids of the documents on the case that answer it; a task none
    answers is left out."""
    if not any(config.kind(k) and config.kind(k).report for _, k, _ in tasks):
        return {}
    docs = _documents(conn, detail.case_id)
    found: dict[str, list[str]] = {}
    for task_id, kind_id, scope in tasks:
        kind = config.kind(kind_id)
        if kind is None or kind.report is None:
            continue
        ids = [d.id for d in docs if _fits(kind, d, scope, detail)]
        if ids:
            found[task_id] = ids
    return found

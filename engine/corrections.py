"""A person's corrections on the Files tab (Story 7.2). Each is the engine's record: who, when, why and what it was
before go into the decision log, and the documents are read or checked again from it.

- A document's types set: one or more, each read as a document of its own over the same pages; the pages are read
  again as each type added (engine/pipeline.py retype_document).
- A document's period set where the service found none or found its title and its columns disagree: stored on the
  document as the person's, and the checks run again.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from . import case_types, jobs
from .configstore import reader
from .db import log_decision, transaction
from .lap import document_types as lap_document_types
from .review_items import close_item
from .util import dumps, now_iso


class CorrectionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _document(conn: sqlite3.Connection, case_id: str, document_id: str) -> sqlite3.Row:
    doc = conn.execute("SELECT * FROM documents WHERE id = ? AND case_id = ?", (document_id, case_id)).fetchone()
    if doc is None or doc["status"] in ("superseded", "duplicate"):
        raise CorrectionError(404, "no such document on this case")
    return doc


MAX_TYPES = 5
"""The most types one set of pages is read as: each is a document of its own over the same pages."""


def same_pages(conn: sqlite3.Connection, doc: sqlite3.Row) -> list[sqlite3.Row]:
    """The documents read from the same pages of the same file, this one first: one per type the pages were read as."""
    from .pipeline import document_pages

    nos = document_pages(doc)
    rows = conn.execute(
        "SELECT * FROM documents WHERE case_id = ? AND file_id = ? AND status NOT IN ('superseded', 'duplicate')"
        " ORDER BY page_from, id", (doc["case_id"], doc["file_id"])).fetchall()
    return [doc] + [r for r in rows if r["id"] != doc["id"] and document_pages(r) == nos]


def apply_types(conn: sqlite3.Connection, root: Path, case_id: str, doc: sqlite3.Row, type_ids: list[str],
                reason: str | None, actor: str, *, keep_item: str | None = None) -> dict:
    """The types a document's pages are read as, set by a person; called inside the caller's transaction.

    Each type is a document of its own over the same pages. A type kept is left as it is. A document whose type is
    no longer wanted is read again as one of the added types, or set aside when none is left; any other added type is
    read as a new document. A document read again or set aside loses the values read or entered under its old type,
    its open review items (but `keep_item`, which the caller decides) and a period a person set: the decision log
    keeps them. Returns what changed, with the job that reads the pages again."""
    from .pipeline import document_pages, effective_types

    wanted = list(dict.fromkeys(t for t in type_ids if t))
    if not wanted:
        raise CorrectionError(422, "a document is given at least one type")
    if len(wanted) > MAX_TYPES:
        raise CorrectionError(422, f"a document is given at most {MAX_TYPES} types")
    known = {t.id for t in reader.load_document_types(root).types} | set(case_types.names(conn, case_id))
    # A loan against property case also takes the checklist's pending types (TC-L14). The service reads only published
    # types, so a document given one is not read again: the person's word is its type, and the checklist counts it.
    by_hand = lap_document_types.assignable_ids(conn, root, case_id)
    unknown = [t for t in wanted if t not in known and t not in by_hand]
    if unknown:
        raise CorrectionError(422, "not a published document type or one made for this case: " + ", ".join(unknown))
    group = same_pages(conn, doc)
    if _reading(conn, case_id, {r["id"] for r in group}):
        raise CorrectionError(409, "these pages are still being read for an earlier change")
    held = {}
    for row in group:
        types = effective_types(row)
        if types and types[0] in wanted and types[0] not in held:
            held[types[0]] = row
    kept = [t for t in wanted if t in held]
    added = [t for t in wanted if t not in held]
    freed = [r for r in group if r["id"] not in {h["id"] for h in held.values()}]
    if not added and not freed:
        raise CorrectionError(422, "the document already has these types")
    reread = list(zip(freed, added))
    set_aside = freed[len(added):]
    fresh = added[len(freed):]
    if by_hand & set(fresh):
        raise CorrectionError(422, "a type marked by hand is not read from the pages, so it can only replace a type they "
                                   "hold, not be added as another document: " + ", ".join(t for t in fresh if t in by_hand))
    cleared: dict[str, list] = {}
    for row, _ in reread:
        cleared[row["id"]] = _clear(conn, case_id, row, actor, keep_item)
    for row, type_id in reread:
        period = json.loads(row["period"]) if row["period"] else None
        conn.execute("UPDATE documents SET assigned_types = ?, status = 'classified', period = ? WHERE id = ?",
                     (json.dumps([type_id]), None if (period or {}).get("source") == "person" else row["period"], row["id"]))
    for row in set_aside:
        cleared[row["id"]] = _clear(conn, case_id, row, actor, keep_item)
        conn.execute("UPDATE documents SET status = 'superseded' WHERE id = ?", (row["id"],))
    # The job reads again only what the service can read; a document marked by hand is left as the person set it.
    job_id = jobs.enqueue(conn, case_id=case_id, kind="retype_document", payload={
        "document_id": doc["id"], "reread": [r["id"] for r, t in reread if t not in by_hand], "add": fresh,
        "pages": document_pages(doc), "types": wanted})
    return {"document_id": doc["id"], "from_types": [t for r in group for t in effective_types(r)[:1]],
            "to_types": wanted, "kept": kept, "reread": {r["id"]: t for r, t in reread},
            "set_aside": [r["id"] for r in set_aside], "added": fresh, "cleared": cleared,
            "reason": (reason or "").strip() or None, "job_id": job_id}


def type_changes(conn: sqlite3.Connection, case_id: str) -> dict[str, dict]:
    """For each document a change of type touches, the latest such change while its pages are read again ("reading")
    or after they could not be ("failed"); a change read to the end leaves nothing."""
    out: dict[str, dict] = {}
    for job in conn.execute("SELECT id, status, payload FROM jobs WHERE case_id = ? AND kind = 'retype_document'"
                            " ORDER BY created_at, id", (case_id,)):
        payload = json.loads(job["payload"])
        state = {"queued": "reading", "running": "reading", "failed": "failed"}.get(job["status"])
        change = {"state": state, "types": payload.get("types") or payload.get("add", []), "job_id": job["id"]}
        for doc_id in {payload.get("document_id"), *payload.get("reread", [])} - {None}:
            out[doc_id] = change
    return {k: v for k, v in out.items() if v["state"]}


def _reading(conn: sqlite3.Connection, case_id: str, ids: set[str]) -> bool:
    """Whether a change to these documents' types is still queued or being read."""
    for job in conn.execute("SELECT payload FROM jobs WHERE case_id = ? AND kind IN ('retype_document', 'reextract')"
                            " AND status IN ('queued', 'running')", (case_id,)):
        payload = json.loads(job["payload"])
        if ids & {payload.get("document_id"), *payload.get("reread", [])}:
            return True
    return False


def _clear(conn: sqlite3.Connection, case_id: str, row: sqlite3.Row, actor: str, keep_item: str | None) -> list:
    """The values a document holds under its old type, removed, and its open review items closed; returned for the
    decision log."""
    values = conn.execute("SELECT field, value, corrected_value, method, status FROM field_values WHERE document_id = ?",
                          (row["id"],)).fetchall()
    refs = [f"document:{row['id']}"] + [f"field:{r['id']}" for r in conn.execute(
        "SELECT id FROM field_values WHERE document_id = ?", (row["id"],))]
    for item in conn.execute(
            f"SELECT id FROM review_items WHERE case_id = ? AND status = 'open' AND ref IN ({','.join('?' * len(refs))})",
            (case_id, *refs)).fetchall():
        if item["id"] != keep_item:
            close_item(conn, item_id=item["id"], decision="waive", reason="The document's type was changed",
                       decided_by=actor)
    conn.execute("DELETE FROM field_values WHERE document_id = ?", (row["id"],))
    return [dict(v) for v in values]


def set_types(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str, type_ids: list[str],
              reason: str, actor: str) -> str:
    """A person's change to the types a document is read as, with the reason; the pages are read again as a job."""
    doc = _document(conn, case_id, document_id)
    with transaction(conn):
        change = apply_types(conn, root, case_id, doc, type_ids, reason, actor)
        log_decision(conn, at=now_iso(), actor=actor, case_id=case_id, action="document.types_changed",
                     detail=dumps(change))
    jobs.wake()
    return change["job_id"]


def period_key(root: Path, type_ids: list[str], start: date, end: date) -> str:
    """The instance key the engine reads for a period (as the service writes it): a month ("Apr 2025"), a quarter
    ("Apr-Jun 2025"), an assessment year for a type that prints one ("AY 2025-26"), else the period's last day."""
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if months == 1:
        return f"{end:%b %Y}"
    if months == 3:
        return f"{start:%b}-{end:%b %Y}"
    docs = (reader.load_ingestion_section(root, "document_types") or {}).get("documents") or []
    by_assessment_year = any(d["document_type"] in type_ids and any(f["name"] == "assessment_year" for f in d["schema"]["fields"])
                             for d in docs)
    if by_assessment_year:
        return f"AY {end.year}-{str(end.year + 1)[2:]}"
    return end.isoformat()


def set_period(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str, start: str, end: str,
               reason: str, actor: str) -> None:
    from .pipeline import effective_types

    doc = _document(conn, case_id, document_id)
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError as e:
        raise CorrectionError(422, "the period is two dates") from e
    if first > last:
        raise CorrectionError(422, "the period starts after it ends")
    before = json.loads(doc["period"]) if doc["period"] else None
    period = {"range": {"start": start, "end": end, "kind": "set", "text": f"{start} to {end}"}, "status": "set",
              "source": "person", "by": actor, "reason": reason.strip()}
    from .pipeline import refresh_case

    with transaction(conn):
        conn.execute("UPDATE documents SET period = ?, instance_key = ? WHERE id = ?",
                     (json.dumps(period), period_key(root, effective_types(doc), first, last), document_id))
        log_decision(conn, at=now_iso(), actor=actor, case_id=case_id, action="document.period_set",
                     detail=dumps({"document_id": document_id, "from": before, "to": {"start": start, "end": end},
                                   "from_key": doc["instance_key"], "reason": reason.strip()}))
    refresh_case(conn, root, case_id)

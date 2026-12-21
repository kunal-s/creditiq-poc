"""Loan against property: what the engine does by itself for a verification once its report is on the case
(docs/lap-functional-requirements.md L-15.4 to L-15.6).

- receive: a needed task with no report linked, offered exactly one report of the case that no other task has,
  links it and moves to "report received" with the file's upload date. A kind with several tasks for one scope
  (two valuers) takes its reports in the order they were uploaded, the first to the first valuer. A report that
  could belong to tasks of more than one scope or kind is never guessed: it stays offered, for a person to link.
  A task a person has linked, or cleared, is never touched.
- read: a linked report's own words are read as an outcome (config `report.read`), kept apart from the outcome a
  person records, with the evidence; the first time one is read the task moves to "read". Only a person sets
  "reviewed", and no status moves back.
- review items (L-15.6): an outcome that needs review (config `review_outcomes`), recorded or read, raises a review
  item of kind `verification` until the task is reviewed or the outcome no longer needs it.

Every automatic step is recorded in the decision log with the actor `system`.
Read-only toward the configuration: never imports the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict

from ..contracts import LapCaseDetail
from ..db import log_decision, transaction
from ..review_items import close_item, raise_item
from ..util import now_iso
from .verification_config import VerificationConfig, term_text
from .verification_reports import offered
from .verification_values import outcome_from_report

SYSTEM = "system"
RECEIVED = "lap.verification.received"
READ = "lap.verification.read"
REVIEW_KIND = "verification"
ROW_COLUMNS = ("id, kind, scope, slot, scope_label, not_needed, status, outcome, document_id, date_initiated, "
               "date_report_received, outcome_read, outcome_read_evidence, linked_by")


def _rows(conn: sqlite3.Connection, case_id: str) -> list[sqlite3.Row]:
    return conn.execute(f"SELECT {ROW_COLUMNS} FROM lap_verifications WHERE case_id = ?", (case_id,)).fetchall()


def _uploaded(conn: sqlite3.Connection, case_id: str) -> dict[str, tuple[str, str]]:
    """document id -> (upload time, document id): the order reports arrived in."""
    return {r["id"]: (r["uploaded_at"], r["id"]) for r in conn.execute(
        "SELECT d.id, f.uploaded_at FROM documents d JOIN files f ON f.id = d.file_id WHERE d.case_id = ?",
        (case_id,))}


def _plan_links(conn: sqlite3.Connection, config: VerificationConfig, detail: LapCaseDetail,
                rows: list[sqlite3.Row]) -> list[tuple[sqlite3.Row, str]]:
    """The (task, document) pairs that can be linked without guessing."""
    ids = config.status_ids()
    reviewed = ids.index("reviewed")
    taken = {r["document_id"] for r in rows if r["document_id"]}
    open_tasks = [r for r in rows if r["not_needed"] is None and r["document_id"] is None
                  and r["linked_by"] is None and ids.index(r["status"]) < reviewed
                  and (k := config.kind(r["kind"])) is not None and k.report is not None]
    if not open_tasks:
        return []
    candidates = offered(conn, config, detail, [(r["id"], r["kind"], r["scope"]) for r in open_tasks])
    groups: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    for r in sorted(open_tasks, key=lambda r: r["slot"]):
        groups[(r["kind"], r["scope"])].append(r)
    offered_to: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for r in open_tasks:
        for doc in candidates.get(r["id"], []):
            if doc not in taken:
                offered_to[doc].add((r["kind"], r["scope"]))
    order = _uploaded(conn, detail.case_id)
    plan: list[tuple[sqlite3.Row, str]] = []
    for group, tasks in groups.items():
        docs = sorted((d for d, where in offered_to.items() if where == {group}), key=lambda d: order.get(d, ("", d)))
        if docs and len(docs) <= len(tasks):
            plan += list(zip(tasks, docs, strict=False))
    return plan


def receive(conn: sqlite3.Connection, config: VerificationConfig, detail: LapCaseDetail) -> bool:
    """Link the reports that can be linked without guessing. True when anything changed."""
    case_id = detail.case_id
    if not _plan_links(conn, config, detail, _rows(conn, case_id)):
        return False
    ids = config.status_ids()
    received_at = ids.index("report_received")
    changed = False
    with transaction(conn):
        # Planned again under the write lock: another request may have linked meanwhile.
        rows = _rows(conn, case_id)
        by_id = {r["id"]: r for r in rows}
        for task, doc in _plan_links(conn, config, detail, rows):
            row = by_id[task["id"]]
            moved = ids.index(row["status"]) < received_at
            uploaded = conn.execute("SELECT f.uploaded_at FROM documents d JOIN files f ON f.id = d.file_id "
                                    "WHERE d.id = ?", (doc,)).fetchone()
            day = (uploaded["uploaded_at"] or "")[:10] or None
            initiated = row["date_initiated"]
            day = day if day and not (initiated and day < initiated) else None
            sets, args = ["document_id = ?", "linked_by = ?", "outcome_read = NULL", "outcome_read_evidence = NULL"], \
                [doc, SYSTEM]
            if moved:
                sets.append("status = ?")
                args.append("report_received")
            if row["date_report_received"] is None and day:
                sets.append("date_report_received = ?")
                args.append(day)
            conn.execute(f"UPDATE lap_verifications SET {', '.join(sets)} WHERE id = ?", (*args, row["id"]))
            log_decision(conn, at=now_iso(), actor=SYSTEM, case_id=case_id, action=RECEIVED, detail=json.dumps({
                "task_id": row["id"], "kind": row["kind"], "scope": row["scope"], "slot": row["slot"],
                "document_id": doc, "status": {"before": row["status"], "after": "report_received" if moved
                                               else row["status"]}, "date_report_received": day}))
            changed = True
    return changed


def read_outcomes(conn: sqlite3.Connection, config: VerificationConfig, case_id: str) -> bool:
    """Read the outcome of each linked report. True when anything changed."""
    ids = config.status_ids()
    pending: list[tuple[sqlite3.Row, str, dict]] = []
    for r in _rows(conn, case_id):
        if r["not_needed"] is not None or r["document_id"] is None:
            continue
        found = outcome_from_report(conn, config, r["kind"], r["document_id"])
        if found is None:
            continue
        outcome, evidence = found
        pending.append((r, outcome, evidence.model_dump()))
    changed = False
    for r, outcome, evidence in pending:
        text = json.dumps(evidence, sort_keys=True)
        if r["outcome_read"] == outcome and r["outcome_read_evidence"] == text:
            continue
        first = r["outcome_read"] is None
        advance = first and ids.index(r["status"]) < ids.index("read")
        with transaction(conn):
            sets, args = ["outcome_read = ?", "outcome_read_evidence = ?"], [outcome, text]
            if advance:
                sets.append("status = ?")
                args.append("read")
            conn.execute(f"UPDATE lap_verifications SET {', '.join(sets)} WHERE id = ?", (*args, r["id"]))
            if first or r["outcome_read"] != outcome:
                log_decision(conn, at=now_iso(), actor=SYSTEM, case_id=case_id, action=READ, detail=json.dumps({
                    "task_id": r["id"], "kind": r["kind"], "scope": r["scope"], "slot": r["slot"],
                    "document_id": r["document_id"], "outcome_read": outcome, "evidence": evidence,
                    "status": {"before": r["status"], "after": "read" if advance else r["status"]}}))
        changed = True
    return changed


# --- Review items (L-15.6) ---


def _summary(config: VerificationConfig, row: sqlite3.Row, outcome: str) -> str:
    kind = config.kind(row["kind"])
    name = term_text(kind.label) if kind else row["kind"]
    where = f" · {row['scope_label']}" if row["scope_label"] else ""
    label = next((term_text(o.label) for o in config.outcomes if o.id == outcome), outcome)
    return f"{name}{where}: {label}"


def effective_outcome(row: sqlite3.Row) -> str | None:
    """The outcome a task stands at: the one a person recorded, else the one read from the report."""
    return row["outcome"] or row["outcome_read"]


def is_flagged(config: VerificationConfig, row: sqlite3.Row) -> bool:
    return (row["not_needed"] is None and row["status"] != "reviewed"
            and config.flags(effective_outcome(row)))


def sync_review(conn: sqlite3.Connection, config: VerificationConfig, case_id: str, *, actor: str = SYSTEM) -> None:
    """Raise a review item for each task whose outcome needs review, and close it when the task is reviewed or the
    outcome no longer needs it. Idempotent."""
    rows = _rows(conn, case_id)
    items = {r["ref"]: r for r in conn.execute(
        "SELECT id, ref, status FROM review_items WHERE case_id = ? AND kind = ?", (case_id, REVIEW_KIND))}
    todo = []
    for r in rows:
        ref = f"{REVIEW_KIND}:{r['id']}"
        item = items.get(ref)
        flagged = is_flagged(config, r)
        if flagged and (item is None or item["status"] != "open"):
            todo.append(("raise", r, ref, item))
        elif not flagged and item is not None and item["status"] == "open":
            todo.append(("close", r, ref, item))
    if not todo:
        return
    with transaction(conn):
        for what, r, ref, item in todo:
            if what == "raise":
                detail = {"task_id": r["id"], "kind": r["kind"], "scope": r["scope"], "outcome": effective_outcome(r)}
                summary = _summary(config, r, effective_outcome(r) or "")
                if item is None:
                    raise_item(conn, case_id=case_id, kind=REVIEW_KIND, ref=ref, summary=summary, detail=detail)
                else:
                    conn.execute("UPDATE review_items SET status = 'open', summary = ?, detail = ?, decision = NULL, "
                                 "reason = NULL, decided_by = NULL, decided_at = NULL WHERE id = ?",
                                 (summary, json.dumps(detail), item["id"]))
            else:
                why = ("The verification is reviewed." if r["status"] == "reviewed" else
                       "The outcome no longer needs review.")
                close_item(conn, item_id=item["id"], decision="confirm", reason=why, decided_by=actor)


def review_item_ids(conn: sqlite3.Connection, case_id: str) -> dict[str, str]:
    """task id -> the id of its open review item."""
    return {r["ref"].split(":", 1)[1]: r["id"] for r in conn.execute(
        "SELECT id, ref FROM review_items WHERE case_id = ? AND kind = ? AND status = 'open'",
        (case_id, REVIEW_KIND))}


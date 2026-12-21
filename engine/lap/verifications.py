"""Loan against property: the legal, technical, field (FI) and RCU verifications of a case, and how each stands
(docs/lap-functional-requirements.md L-15; config/lap_verifications.yaml).

The tasks are proposed from the configuration and the case's own form: each kind of `property` scope for
every property (the technical kind once per valuer, the number by the loan amount's band; a residence FI only
for a self-occupied property), each kind of `applicant` scope for the applicants its rule picks (a residence FI
for every applicant whose income is counted, an office FI for the self-employed), each kind of `case` scope
once. A received report on the case is offered for the task it answers (verification_reports.py). Proposing is idempotent and runs whenever the tasks are read or changed, so the tasks
follow the case:

- a property or applicant added later gets its tasks; a task the configuration proposes again is needed again;
- a property or applicant taken off keeps its tasks, marked no longer needed (never deleted), as does a task
  the configuration no longer proposes (fewer valuers after the loan amount fell, a profile that changed);
- each task keeps the property's or applicant's name as last given, so one no longer on the case is still named.

A person changes a task with a reason (status, vendor, dates, outcome, remarks, a linked document on the
case); each change is checked against the configuration and recorded in the decision log with who, when,
why and each value before and after, as the other changes to a loan against property case are
(engine/lap/edit.py). An outcome is refused before the report is received.

The engine also acts by itself (verification_auto.py; L-15.4 to L-15.6): a report on the case that answers one
task is linked to it and the task moves to "report received"; the outcome its words mean is read and kept apart
from the outcome a person records, the task moving to "read"; only a person sets "reviewed". Each of these is in
the decision log with the actor `system`, and a person's link is never replaced. An outcome that needs review
(config `review_outcomes`) raises a review item of kind `verification` until the task is reviewed. The documents
risk containment is asked to look at are chosen and fixed by rcu.py when that task is initiated.

Read-only toward the configuration: never imports the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from ..config import find_user_by_id
from ..contracts import (
    LapCaseDetail,
    LapVerificationChange,
    LapVerificationDocument,
    LapVerificationKind,
    LapVerificationLabel,
    LapVerifications,
    LapVerificationTask,
)
from ..contracts.lap_verifications import LapOutcomeEvidence
from ..db import log_decision, transaction
from ..pipeline import effective_types
from ..util import now_iso, stable_id
from .config import load_lap_config
from .policy import load_policy
from .labels import applicant_label, property_label
from .read import lap_case
from .verification_config import Kind, VerificationConfig, load_verification_config
from .verification_reports import offered
from .verification_auto import SYSTEM as AUTO_ACTOR, is_flagged, read_outcomes, receive, review_item_ids, sync_review
from .verification_values import report_view
from . import rcu as rcu_sampling

CASE_SCOPE = "case"
APPLICANT_SCOPE = "applicant"
CHANGED = "lap.verification.changed"
PROPOSED = "lap.verifications.proposed"
SYSTEM = AUTO_ACTOR
RCU_KIND = "rcu"
FIELDS = ("status", "vendor", "date_initiated", "date_report_received", "outcome", "remarks", "document_id")
TEXT_FIELDS = ("vendor", "remarks")
COLUMNS = ("id, kind, scope, slot, scope_label, not_needed, status, vendor, date_initiated, date_report_received, "
           "outcome, remarks, document_id, changed_at, changed_by, outcome_read, outcome_read_evidence, linked_by")


class VerificationError(ValueError):
    """The tasks cannot be read or the change cannot be made: `status` is the HTTP status the API answers
    with (404 no form or no task, 409 not allowed in the task's state, 422 a value refused)."""

    def __init__(self, message: str, status: int = 422) -> None:
        self.status = status
        super().__init__(message)


@dataclass(frozen=True)
class _Slot:
    kind: str
    scope: str
    slot: int


def _form(conn: sqlite3.Connection, case_id: str) -> LapCaseDetail:
    detail = lap_case(conn, case_id)
    if detail is None:
        raise VerificationError(f"case {case_id!r} has no loan against property form", 404)
    return detail


def _amount(detail: LapCaseDetail) -> int | None:
    value = detail.loan.get("loan_amount_inr")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# --- Proposing the tasks ---


def _scopes(kind: Kind, detail: LapCaseDetail) -> list[tuple[str, str | None]]:
    """The scopes the kind is proposed for on the case as it stands, each with its name."""
    lap_config = load_lap_config()
    if kind.scope == CASE_SCOPE:
        return [(CASE_SCOPE, None)]
    if kind.scope == APPLICANT_SCOPE:
        who = kind.who
        income = load_policy().income
        return [(a.key, applicant_label(lap_config, a.name, a.role)) for a in detail.applicants
                if a.profile not in who.not_profiles and (not who.profiles or a.profile in who.profiles)
                and (not who.income or (a.role in income.roles and a.profile not in income.excluded_profiles))]
    return [(p.key, property_label(lap_config, p.seq, p.values)) for p in detail.properties
            if kind.occupancy is None or p.values.get("occupancy") in kind.occupancy]


def _wanted(config: VerificationConfig, detail: LapCaseDetail) -> dict[_Slot, str | None]:
    """Every task the configuration proposes for the case as it stands, with its property's or applicant's name."""
    amount = _amount(detail)
    wanted: dict[_Slot, str | None] = {}
    for kind in config.kinds:
        count = config.tasks_of(kind, amount)
        scopes = _scopes(kind, detail)
        for scope, label in scopes:
            for slot in range(1, count + 1):
                wanted[_Slot(kind.id, scope, slot)] = label
    return wanted


def _rows(conn: sqlite3.Connection, case_id: str) -> list[sqlite3.Row]:
    return conn.execute(f"SELECT {COLUMNS} FROM lap_verifications WHERE case_id = ?", (case_id,)).fetchall()


def _plan(config: VerificationConfig, detail: LapCaseDetail,
          rows: Iterable[sqlite3.Row]) -> tuple[list[tuple[str, tuple]], dict[str, list[str]]]:
    """The writes that bring the stored tasks in line with what is proposed, and what they do."""
    wanted = _wanted(config, detail)
    stored = {_Slot(r["kind"], r["scope"], r["slot"]): r for r in rows}
    on_case = {p.key for p in detail.properties}
    first = config.status_ids()[0]
    writes: list[tuple[str, tuple]] = []
    done: dict[str, list[str]] = {"added": [], "needed_again": [], "no_longer_needed": []}
    for at, label in wanted.items():
        row = stored.get(at)
        if row is None:
            task_id = stable_id("VT", detail.case_id, at.kind, at.scope, at.slot)
            writes.append(("INSERT INTO lap_verifications (id, case_id, kind, scope, slot, scope_label, status, "
                           "proposed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                           "ON CONFLICT (case_id, kind, scope, slot) DO NOTHING",
                           (task_id, detail.case_id, at.kind, at.scope, at.slot, label, first, now_iso())))
            done["added"].append(task_id)
        elif row["not_needed"] is not None or row["scope_label"] != label:
            writes.append(("UPDATE lap_verifications SET not_needed = NULL, scope_label = ? WHERE id = ?",
                           (label, row["id"])))
            if row["not_needed"] is not None:
                done["needed_again"].append(row["id"])
    for at, row in stored.items():
        if at in wanted:
            continue
        kind = config.kind(at.kind)
        gone = at.scope != CASE_SCOPE and at.scope not in on_case and (kind is None or kind.scope == "property")
        why = "property_removed" if gone else "not_proposed"
        if row["not_needed"] != why:
            writes.append(("UPDATE lap_verifications SET not_needed = ? WHERE id = ?", (why, row["id"])))
            done["no_longer_needed"].append(row["id"])
    return writes, {k: v for k, v in done.items() if v}


def propose(conn: sqlite3.Connection, case_id: str, config: VerificationConfig | None = None) -> None:
    """Bring the case's tasks in line with what the configuration proposes for it now. Idempotent: when
    nothing differs, nothing is written. What changed is recorded in the decision log, by the system."""
    config = config or load_verification_config()
    detail = _form(conn, case_id)
    writes, _ = _plan(config, detail, _rows(conn, case_id))
    if not writes:
        return
    with transaction(conn):
        # Planned again under the write lock: another request may have proposed them meanwhile.
        writes, done = _plan(config, detail, _rows(conn, case_id))
        for sql, params in writes:
            conn.execute(sql, params)
        if done:
            log_decision(conn, at=now_iso(), actor=SYSTEM, case_id=case_id, action=PROPOSED, detail=json.dumps(done))


# --- Reading them ---


def _key_number(key: str) -> tuple[int, str]:
    found = re.fullmatch(r"[a-z]+(\d+)", key)
    return (int(found.group(1)) if found else 0, key)


def _order(config: VerificationConfig, detail: LapCaseDetail):
    """Properties in the form's order, then the applicants in theirs, those no longer on the case after
    them, then the case; within each, the kinds as configured; then the slot."""
    seqs = {p.key: (0, p.seq) for p in detail.properties} | {a.key: (1, a.seq) for a in detail.applicants}
    kinds = {k.id: i for i, k in enumerate(config.kinds)}

    def key(row: sqlite3.Row) -> tuple:
        scope = row["scope"]
        group, place = (3, 0) if scope == CASE_SCOPE else seqs.get(scope, (2, _key_number(scope)[0]))
        return (group, place, scope, kinds.get(row["kind"], len(kinds)), row["kind"], row["slot"])

    return key


def _date(value: str | None) -> dt.date | None:
    return dt.date.fromisoformat(value) if value else None


def _task(row: sqlite3.Row, reports: list[str], config: VerificationConfig, *, review_item: str | None,
          report=None, rcu=None) -> LapVerificationTask:
    by = row["changed_by"]
    person = find_user_by_id(by) if by else None
    evidence = row["outcome_read_evidence"]
    return LapVerificationTask(
        id=row["id"], kind=row["kind"], scope=row["scope"], scope_label=row["scope_label"], slot=row["slot"],
        needed=row["not_needed"] is None, not_needed=row["not_needed"], status=row["status"],
        vendor=row["vendor"], date_initiated=_date(row["date_initiated"]),
        date_report_received=_date(row["date_report_received"]), outcome=row["outcome"], remarks=row["remarks"],
        document_id=row["document_id"], linked_by=row["linked_by"], outcome_read=row["outcome_read"],
        outcome_read_evidence=LapOutcomeEvidence.model_validate_json(evidence) if evidence else None,
        flagged=is_flagged(config, row), review_item_id=review_item, report=report, rcu=rcu,
        reports=reports, changed_at=row["changed_at"], changed_by=by,
        changed_by_name=person["name"] if person else by,
    )


def _documents(conn: sqlite3.Connection, case_id: str) -> list[LapVerificationDocument]:
    return [
        LapVerificationDocument(id=r["id"], file_name=r["original_name"], page_from=r["page_from"],
                                page_to=r["page_to"], types=effective_types(r))
        for r in conn.execute(
            "SELECT d.*, f.original_name FROM documents d JOIN files f ON f.id = d.file_id "
            "WHERE d.case_id = ? AND d.status <> 'duplicate' ORDER BY f.original_name, d.page_from, d.id",
            (case_id,),
        )
    ]


def sync(conn: sqlite3.Connection, case_id: str, config: VerificationConfig | None = None, *,
         actor: str = SYSTEM) -> None:
    """Bring the case's tasks in line with the case as it stands now: propose them, link the reports that can be
    linked without guessing, read their outcomes, and raise or close the review items. Idempotent; every step the
    engine takes is in the decision log."""
    config = config or load_verification_config()
    propose(conn, case_id, config)
    detail = _form(conn, case_id)
    receive(conn, config, detail)
    read_outcomes(conn, config, case_id)
    sync_review(conn, config, case_id, actor=actor)


def list_tasks(conn: sqlite3.Connection, case_id: str, config: VerificationConfig | None = None) -> LapVerifications:
    """The case's tasks, synced first if anything changed, with the configuration's words for them."""
    config = config or load_verification_config()
    sync(conn, case_id, config)
    detail = _form(conn, case_id)
    rows = sorted(_rows(conn, case_id), key=_order(config, detail))
    reports = offered(conn, config, detail, [(r["id"], r["kind"], r["scope"]) for r in rows if r["not_needed"] is None])
    items = review_item_ids(conn, case_id)
    amount = _amount(detail)
    tasks = []
    for r in rows:
        kind = config.kind(r["kind"])
        shown = report_view(conn, kind, case_id, r["document_id"]) if kind else None
        pack = rcu_sampling.pack(conn, config, case_id, r["id"], amount) \
            if r["kind"] == RCU_KIND and r["not_needed"] is None else None
        tasks.append(_task(r, reports.get(r["id"], []), config, review_item=items.get(r["id"]), report=shown, rcu=pack))
    return LapVerifications(
        case_id=case_id,
        kinds=[LapVerificationKind(id=k.id, label=k.label, scope=k.scope, slot_label=k.slot_label, outcomes=k.outcomes)
               for k in config.kinds],
        statuses=[LapVerificationLabel(id=s.id, label=s.label) for s in config.statuses],
        outcomes=[LapVerificationLabel(id=o.id, label=o.label) for o in config.outcomes],
        review_outcomes=list(config.review_outcomes),
        outcome_from=config.outcome_from,
        tasks=tasks,
        documents=_documents(conn, case_id),
    )


# --- Changing one ---


def _stored(row: sqlite3.Row) -> dict[str, str | None]:
    return {name: row[name] for name in FIELDS}


def _given(body: LapVerificationChange) -> dict[str, str | None]:
    """The fields the change sends, as they are stored: text trimmed (blank clears it), dates as ISO days."""
    given: dict[str, str | None] = {}
    for name in FIELDS:
        if name not in body.model_fields_set:
            continue
        value = getattr(body, name)
        if isinstance(value, dt.date):
            value = value.isoformat()
        elif isinstance(value, str):
            value = value.strip() or None
        given[name] = value
    return given


def _check(conn: sqlite3.Connection, config: VerificationConfig, case_id: str, kind_id: str,
           after: dict[str, str | None], given: dict[str, str | None]) -> None:
    """The task as it would be after the change, against the configuration. Raises VerificationError."""
    if after["status"] is None or after["status"] not in config.status_ids():
        raise VerificationError(f"status must be one of {config.status_ids()}, not {after['status']!r}")
    allowed = config.kind_outcomes(kind_id)
    if after["outcome"] is not None and after["outcome"] not in allowed:
        raise VerificationError(f"outcome of a {kind_id} verification must be one of {allowed}, "
                                f"not {after['outcome']!r}")
    if after["outcome"] is not None and not config.allows_outcome(after["status"]):
        raise VerificationError("an outcome is recorded only once the report is received", 409)
    started, received = after["date_initiated"], after["date_report_received"]
    if started and received and received < started:
        raise VerificationError("the report cannot be received before the verification was initiated")
    document = given.get("document_id")
    if document is not None and conn.execute("SELECT 1 FROM documents WHERE id = ? AND case_id = ?",
                                             (document, case_id)).fetchone() is None:
        raise VerificationError(f"document {document!r} is not on this case")


def change(conn: sqlite3.Connection, case_id: str, task_id: str, body: LapVerificationChange, *, actor: str,
           config: VerificationConfig | None = None) -> LapVerifications:
    """A person's change to one task: the fields sent, with the reason, checked and recorded."""
    config = config or load_verification_config()
    sync(conn, case_id, config)
    given = _given(body)
    with transaction(conn):
        row = conn.execute(f"SELECT {COLUMNS} FROM lap_verifications WHERE id = ? AND case_id = ?",
                           (task_id, case_id)).fetchone()
        if row is None:
            raise VerificationError(f"case {case_id!r} has no verification {task_id!r}", 404)
        before = _stored(row)
        after = {**before, **given}
        changed = {name: {"before": before[name], "after": after[name]} for name in FIELDS
                   if before[name] != after[name]}
        if not changed:
            raise VerificationError("the change changes nothing")
        _check(conn, config, case_id, row["kind"], after, given)
        at = now_iso()
        assignments = ", ".join(f"{name} = ?" for name in changed)
        # A person's link (or their clearing of it) is theirs: the engine never replaces it. A different report is
        # read afresh.
        relinked = ", linked_by = ?, outcome_read = NULL, outcome_read_evidence = NULL" if "document_id" in changed else ""
        conn.execute(f"UPDATE lap_verifications SET {assignments}{relinked}, changed_at = ?, changed_by = ? WHERE id = ?",
                     (*(after[name] for name in changed), *((actor,) if relinked else ()), at, actor, task_id))
        if row["kind"] == RCU_KIND and config.status_ids().index(after["status"]) >= config.status_ids().index("initiated"):
            rcu_sampling.freeze(conn, config, case_id, task_id, _amount(_form(conn, case_id)), actor)
        log_decision(conn, at=at, actor=actor, case_id=case_id, action=CHANGED, detail=json.dumps({
            "reason": body.reason, "task_id": task_id, "kind": row["kind"], "scope": row["scope"],
            "slot": row["slot"], "changed": changed,
        }))
    read_outcomes(conn, config, case_id)
    sync_review(conn, config, case_id, actor=actor)
    return list_tasks(conn, case_id, config)

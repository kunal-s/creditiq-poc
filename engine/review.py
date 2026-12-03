"""Review decisions (F-17.5): confirm, correct, waive or assign.

Every decision is an overlay with its reason: the system's value and the
person's are both kept (field values keep `value` and `corrected_value`;
a type assignment keeps the original classification), and the decision is
written to the append-only decision log. Nothing here touches
configuration (principle 4).

- field:        confirm, or correct (value and reason required).
- type:         assign a type from the closed list (extraction then re-runs
                for that document), or waive with a reason (not needed).
- quality:      confirm a readable grade-C copy; waive with a reason when
                every checklist item the document serves is non-mandatory;
                correct = manual entry of the values (F-07.5) by a maker,
                which a different person with the checker permission
                confirms on the resulting manual_entry item (F-03.4).
- manual_entry: a manual entry or a changed figure (engine/figure_edits.py),
                confirmed by a checker who is not the maker; a changed
                figure may also be sent back (waive) with a reason.
- party:        confirm the attribution, or correct it (value: party id,
                or "none") with a reason (F-10.5).
- split:        confirm a document found inside a file, or waive it (with a reason) as part of
                the file's own document.
- finding:      confirm as valid, or waive (F-17.4), with a comment of at
                least three characters either way, as on the
                cross-verification board. One escalated from the board is
                decided by the Credit Manager only, and the decision resolves
                the escalation (engine/review_items.py).

An item is read again under the write lock before it is decided, so a
decision or an escalation recorded meanwhile is never overridden.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from . import case_types, cases, completeness, corrections, figure_edits, jobs, recalculation
from .configstore import reader
from .contracts import ReviewDecisionRequest, ReviewItem
from .db import log_decision, transaction
from .lap import document_types as lap_document_types
from .pipeline import effective_types, refresh_case
from .review_items import close_item, reopen_item, resolve_escalation
from .util import dumps, now_iso, stable_id

log = logging.getLogger("creditiq.review")

FINDING_COMMENT = "a comment is required for every decision on a discrepancy"


class ReviewError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _require(cond: bool, message: str, status: int = 422) -> None:
    if not cond:
        raise ReviewError(status, message)


def _item(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise ReviewError(404, f"no review item {item_id!r}")
    return row


def _doc(conn: sqlite3.Connection, detail: dict) -> sqlite3.Row | None:
    if not detail.get("document_id"):
        return None
    return conn.execute("SELECT * FROM documents WHERE id = ?", (detail["document_id"],)).fetchone()


def _settle_document(conn: sqlite3.Connection, document_id: str) -> None:
    """A document in review is accepted once no value of it awaits review."""
    open_values = conn.execute(
        "SELECT COUNT(*) FROM field_values WHERE document_id = ? AND status = 'in_review'", (document_id,)
    ).fetchone()[0]
    if not open_values:
        conn.execute("UPDATE documents SET status = 'accepted' WHERE id = ? AND status = 'in_review'", (document_id,))


def _items_served(conn: sqlite3.Connection, root: Path, case_id: str, types: list[str]):
    case = cases.get_case(conn, case_id)
    data = completeness.load_case_data(conn, case)
    items, _ = completeness.applicable_items(root, case, data)
    type_defs = {t.id: t for t in reader.load_document_types(root).types}
    mapped = case_types.satisfies(conn, case_id)
    served = {i for t in types if t in type_defs for i in type_defs[t].satisfies} | {i for t in types for i in mapped.get(t, ())}
    return [i for i in items if i.id in served]


def decide(
    conn: sqlite3.Connection, root: Path, item_id: str, body: ReviewDecisionRequest, user: dict
) -> ReviewItem:
    reason = (body.reason or "").strip() or None
    permissions = set(user["permissions"])
    decided_by = user["id"]
    retyped: dict | None = None
    # A decision that puts a person's value in force recalculates the case: what it reads now is kept, to say
    # afterwards what the change moved (engine/recalculation.py).
    change = _value_change(conn, item_id, body, user)
    before = _snapshot(conn, root, change[0]) if change else None

    with transaction(conn):
        # Read under the write lock: a decision, or an escalation from the cross-verification board,
        # recorded since the queue was read is seen here and never overridden.
        item = _item(conn, item_id)
        _require(item["status"] == "open", "this item has already been decided", 409)
        kind, decision = item["kind"], body.decision
        detail = json.loads(item["detail"] or "{}")
        case_id = item["case_id"]
        log: dict = {"item_id": item_id, "kind": kind, "ref": item["ref"], "decision": decision, "reason": reason}

        if kind == "finding":
            # Escalated from the cross-verification board (engine/xv.py): only the Credit Manager
            # decides it. Every decision on a discrepancy, a confirmation as well as a waiver, is kept
            # with a comment, as the board asks for one.
            if detail.get("escalation") and "finding.escalation" not in permissions:
                raise ReviewError(403, "an escalated discrepancy is decided by the Credit Manager")
            _require(reason is not None and len(reason) >= 3, FINDING_COMMENT)
        if decision in ("correct", "waive"):
            _require(reason is not None, f"a reason is required to {decision}")

        if kind == "field":
            fv = conn.execute("SELECT * FROM field_values WHERE id = ?", (detail.get("field_value_id"),)).fetchone()
            _require(fv is not None, "the field value no longer exists", 409)
            _require(not figure_edits.pending_edit(conn, case_id, fv["id"]),
                     "a change to this figure is awaiting the Credit Manager's check", 409)
            if decision == "confirm":
                conn.execute("UPDATE field_values SET status = 'accepted' WHERE id = ?", (fv["id"],))
            elif decision == "correct":
                _require(body.value is not None, "a corrected value is required")
                conn.execute(
                    "UPDATE field_values SET corrected_value = ?, status = 'corrected' WHERE id = ?",
                    (json.dumps(body.value), fv["id"]),
                )
                log.update(field=fv["field"], system_value=json.loads(fv["value"]), corrected_value=body.value)
            else:
                raise ReviewError(422, "a field value is confirmed or corrected")
            _settle_document(conn, fv["document_id"])

        elif kind == "type":
            doc = _doc(conn, detail)
            _require(doc is not None, "the document no longer exists", 409)
            if decision == "assign":
                # The closed list, or a type a person made for this case (F-09.8). A loan against property case
                # also takes its pending types (TC-L14): the service reads only published types, so such a
                # document is not read again; the person's word is its type.
                type_ids = {t.id for t in reader.load_document_types(root).types} | set(case_types.names(conn, case_id))
                by_hand = lap_document_types.assignable_ids(conn, root, case_id)
                _require(isinstance(body.value, str) and body.value in type_ids | by_hand,
                         "assign needs a document type id from the closed list or one made for this case")
                # The same change as a document's types set on the Files tab (engine/corrections.py).
                try:
                    # Only this document's type: the other types its pages were read as stay as they are.
                    others = [effective_types(r)[0] for r in corrections.same_pages(conn, doc)[1:] if effective_types(r)]
                    retyped = corrections.apply_types(conn, root, case_id, doc, [*others, body.value], reason,
                                                      user["id"], keep_item=item_id)
                except corrections.CorrectionError as e:
                    raise ReviewError(e.status, str(e)) from e
                log.update(document_id=doc["id"], assigned_type=body.value,
                           classification=json.loads(doc["classification"] or "null"), job_id=retyped["job_id"],
                           types_change=retyped)
            elif decision == "waive":
                log.update(document_id=doc["id"])
            else:
                raise ReviewError(422, "an unclassified document is assigned a type, or waived as not needed")

        elif kind == "quality":
            doc = _doc(conn, detail)
            if decision == "confirm":
                _require(doc is None or doc["grade"] != "U",
                         "an unreadable document needs a better copy, manual entry or a waiver")
            elif decision == "waive":
                if doc is not None:
                    served = _items_served(conn, root, case_id, effective_types(doc))
                    mandatory = [i.name for i in served if i.blocking]
                    _require(not mandatory, "only a non-mandatory item can be waived: " + ", ".join(mandatory))
                    for i in served:
                        conn.execute(
                            """INSERT INTO checklist_waivers (case_id, item_id, reason, decided_by, decided_at,
                                   review_item_id) VALUES (?, ?, ?, ?, ?, ?)
                               ON CONFLICT(case_id, item_id) DO NOTHING""",
                            (case_id, i.id, reason, user["id"], now_iso(), item_id),
                        )
                    log.update(waived_items=[i.id for i in served])
            elif decision == "correct":
                _manual_entry(conn, root, item, doc, body, user, reason, log)
            else:
                raise ReviewError(422, "a quality exception is confirmed, waived or entered manually")

        elif kind == "manual_entry" and detail.get("field_value_id"):
            # A figure a person changed (engine/figure_edits.py): approved, or sent back with a reason.
            _require("manual.check" in permissions, "checking a changed figure needs the checker permission", 403)
            _require(item["maker"] != user["id"], "the checker must be a different person from the maker", 403)
            try:
                figure_edits.check_edit(conn, detail, decision, log, checker=user["id"])
            except figure_edits.EditError as e:
                raise ReviewError(e.status, str(e)) from e
            _settle_document(conn, detail["document_id"])

        elif kind == "manual_entry":
            _require("manual.check" in permissions, "confirming a manual entry needs the checker permission", 403)
            _require(item["maker"] != user["id"], "the checker must be a different person from the maker", 403)
            _require(decision == "confirm", "a manual entry is confirmed by the checker")
            doc = _doc(conn, detail)
            _require(doc is not None, "the document no longer exists", 409)
            conn.execute(
                "UPDATE field_values SET status = 'accepted' WHERE document_id = ? AND method = 'manual'", (doc["id"],)
            )
            conn.execute("UPDATE documents SET status = 'accepted' WHERE id = ?", (doc["id"],))
            log.update(document_id=doc["id"], maker=item["maker"])

        elif kind == "party":
            doc = _doc(conn, detail)
            _require(doc is not None, "the document no longer exists", 409)
            if decision == "confirm":
                override = doc["party_id"] or "none"
            elif decision == "correct":
                value = str(body.value or "")
                exists = conn.execute(
                    "SELECT 1 FROM parties WHERE id = ? AND case_id = ?", (value, case_id)
                ).fetchone()
                _require(value == "none" or exists is not None, "correct needs a party id of this case, or 'none'")
                override = value
            else:
                raise ReviewError(422, "an attribution is confirmed or corrected")
            conn.execute("UPDATE documents SET party_override = ? WHERE id = ?", (override, doc["id"]))
            log.update(document_id=doc["id"], system_party=doc["party_id"], party=override)

        elif kind == "split":
            _require(decision in ("confirm", "waive"), "a document found inside a file is confirmed, or waived as part of the file's own document")
            if decision == "waive" and detail.get("document_id"):
                # Not a document of its own: it is held in the file's own document, and no longer counts.
                own = conn.execute(
                    """SELECT id FROM documents WHERE case_id = ? AND file_id = ? AND id <> ? AND split_uncertain = 0
                       ORDER BY page_from LIMIT 1""", (case_id, detail.get("file_id"), detail["document_id"])).fetchone()
                conn.execute("UPDATE documents SET status = 'duplicate', duplicate_of = ? WHERE id = ? AND case_id = ?",
                             (own["id"] if own else None, detail["document_id"], case_id))
                log.update(document_id=detail["document_id"], held_in=own["id"] if own else None)
        elif kind == "finding":
            # F-17.4, C5: a person accepts the flag as valid (confirm) or finds
            # it not valid (waive, with the reason). The finding itself stays.
            _require(decision in ("confirm", "waive"), "a finding is confirmed as valid or waived with a reason")
            finding_id = detail.get("finding_id") or item["ref"].removeprefix("finding:")
            resolve_escalation(conn, case_id=case_id, finding_id=finding_id, resolved_by=decided_by)
        elif kind == "mapping":
            # F-09.9: a case document type proposed to satisfy a mandatory checklist item.
            try:
                log.update(case_types.decide_mapping(conn, detail, decision, user))
            except case_types.CaseTypeError as e:
                raise ReviewError(e.status, str(e)) from e
        elif kind == "integrity":
            # F-07A: what the file's own bytes said about its history. A person
            # confirms the file stands out (and asks for the issuer's copy) or
            # waives it with the reason it is explained. The findings stay on the file.
            _require(decision in ("confirm", "waive"),
                     "a file's integrity is confirmed as standing out or waived with a reason")
        else:
            raise ReviewError(422, f"{kind} items are decided elsewhere")

        close_item(conn, item_id=item_id, decision=decision, reason=reason, decided_by=decided_by)
        log_decision(conn, at=now_iso(), actor=user["id"], case_id=case_id, action="review.decided",
                     detail=dumps(log))

    if retyped:
        jobs.wake()
    refresh_case(conn, root, case_id)
    if change and before is not None:
        _record_recalculation(conn, root, case_id, change, before, decided_by)
    row = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
    from .reads import review_item

    return review_item(row)


def _snapshot(conn: sqlite3.Connection, root: Path, case_id: str) -> recalculation.Snapshot | None:
    """The case as it reads now, for the recalculation record; None when it cannot be read. The record is a
    report on the decision, so it never stands in the decision's way."""
    try:
        return recalculation.snapshot(conn, root, case_id)
    except Exception:   # noqa: BLE001 - reported in the log; the decision goes ahead without its record
        log.exception("case %s: the figures before the change could not be read for the recalculation record", case_id)
        return None


def _record_recalculation(conn: sqlite3.Connection, root: Path, case_id: str, change: tuple[str, str, dict],
                          before: recalculation.Snapshot, decided_by: str) -> None:
    """Write what the decision moved. The decision is already in force and its checks have re-run; a failure here
    is logged and leaves the decision as it is."""
    try:
        after = recalculation.snapshot(conn, root, case_id)
        what = recalculation.trigger(conn, root, change[1], **change[2])
        if after is not None and what is not None:
            with transaction(conn):
                recalculation.record(conn, case_id, approved_by=decided_by, what=what, before=before, after=after)
    except Exception:   # noqa: BLE001 - reported in the log; the decision stands
        log.exception("case %s: the recalculation after field %s could not be recorded", case_id, change[1])


def _value_change(conn: sqlite3.Connection, item_id: str, body: ReviewDecisionRequest,
                  user: dict) -> tuple[str, str, dict] | None:
    """(case id, field value id, what changes) when this decision puts a different value in force: a checker
    approving a changed figure, or correcting a value held for review. None for every other decision."""
    item = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
    if item is None or item["status"] != "open":
        return None
    detail = json.loads(item["detail"] or "{}")
    fv_id = detail.get("field_value_id")
    if not fv_id:
        return None
    if item["kind"] == "manual_entry" and body.decision == "confirm":
        return item["case_id"], fv_id, {"from_value": detail.get("from"), "to_value": detail.get("to"),
                                        "reason": detail.get("reason"), "changed_by": detail.get("maker_name")}
    if item["kind"] == "field" and body.decision == "correct" and body.value is not None:
        fv = conn.execute("SELECT value, corrected_value, status FROM field_values WHERE id = ?", (fv_id,)).fetchone()
        if fv is None:
            return None
        was = fv["corrected_value"] if fv["status"] == "corrected" and fv["corrected_value"] is not None else fv["value"]
        return item["case_id"], fv_id, {"from_value": json.loads(was) if was is not None else None,
                                        "to_value": body.value, "reason": (body.reason or "").strip() or None,
                                        "changed_by": user["name"]}
    return None


def _manual_entry(
    conn: sqlite3.Connection,
    root: Path,
    item: sqlite3.Row,
    doc: sqlite3.Row | None,
    body: ReviewDecisionRequest,
    user: dict,
    reason: str | None,
    log: dict,
) -> None:
    """F-07.5: the maker enters the values of an unreadable document from its
    type's dictionary; they wait for a checker."""
    _require("manual.make" in set(user["permissions"]), "manual entry needs the maker permission", 403)
    _require(doc is not None, "manual entry is for a document; this exception is a whole file")
    _require(bool(body.values), "manual entry needs the values, by field")
    types = effective_types(doc)
    if not types:
        type_ids = {t.id for t in reader.load_document_types(root).types}
        _require(isinstance(body.value, str) and body.value in type_ids,
                 "give the document's type (value) with a manual entry, as it could not be classified")
        types = [body.value]
        conn.execute("UPDATE documents SET assigned_types = ? WHERE id = ?", (json.dumps(types), doc["id"]))
    allowed: set[str] = set()
    for d in reader.load_ingestion_section(root, "document_types")["documents"]:
        if d["document_type"] in types:
            allowed |= {f["name"] for f in d["schema"]["fields"]} | {t["name"] for t in d["schema"]["tables"]}
    unknown = [k for k in body.values if k.split("[", 1)[0].split(".", 1)[0] not in allowed]
    _require(not unknown, f"not fields of this document type: {', '.join(unknown)}")
    cap = reader.manual_entry_cap(root)
    for name, value in body.values.items():
        conn.execute(
            """INSERT INTO field_values (id, case_id, document_id, field, value, raw, evidence, method, confidence,
                   confidence_components, status)
               VALUES (?, ?, ?, ?, ?, NULL, ?, 'manual', ?, ?, 'in_review')
               ON CONFLICT(id) DO UPDATE SET value = excluded.value, method = 'manual',
                   confidence = excluded.confidence, status = 'in_review'""",
            (
                stable_id("FV", doc["id"], name),
                item["case_id"],
                doc["id"],
                name,
                json.dumps(value),
                json.dumps({"document_id": doc["id"], "page": doc["page_from"], "bbox": None}),
                cap,
                json.dumps({"cap.manual_entry": cap}),
            ),
        )
    reopen_item(
        conn,
        case_id=item["case_id"],
        kind="manual_entry",
        ref=f"document:{doc['id']}",
        summary=f"Manual entry of {len(body.values)} value(s) by {user['name']}, awaiting a checker",
        detail={"document_id": doc["id"], "fields": sorted(body.values)},
        maker=user["id"],
    )
    log.update(document_id=doc["id"], manual_values=body.values)

"""The consolidated pre-login query list (F-14).

One list for the RM to take to the customer, in three groups:
- documents needed: missing checklist items and coverage gaps;
- documents to redo: defective or outdated copies, and quality exceptions
  with the plain re-scan request from config/ingestion/quality.yaml;
- clarifications: label mismatches and party flags still open.

Phrasing comes from config/app.yaml `query_phrasing`. The list is refreshed
whenever the case changes; an item that no longer applies is kept and shown
as resolved (F-14.4). Nothing is sent from the system (F-14.3).

A loan against property case differs in four ways, each read from configuration:
- its required fields are its own, each named for an applicant or a property (config/lap_required_fields.yaml);
- documents are asked for only for the checklist stages the case's bank stage has reached
  (config/app.yaml `lap_request_stages`, L-14.3); later-stage items stay on the checklist, unasked;
- a cross-check finding is asked about only while its rule runs for the product
  (config/crosschecks.yaml `products`);
- an item that dropped out because it no longer applies (its checklist item is not on the case's
  checklist, or is not asked for at this stage; its rule does not run for the product) is kept as
  "no longer needed" (`resolved = 2`), apart from one that was met (`resolved = 1`).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import cam_review, cases, completeness
from .config import load_app_config
from .configstore import reader
from .lap import PRODUCT as LAP_PRODUCT
from .parties import case_product, hint_types
from .util import stable_id

RESOLVED = 1
NO_LONGER_NEEDED = 2
"""Values of query_items.resolved besides 0 (open): the need was met, or the item no longer applies."""


def _phrasing() -> dict[str, str]:
    return load_app_config()["query_phrasing"]


def _join_names(names: list[str]) -> str:
    names = [n for n in dict.fromkeys(names) if n]
    if len(names) <= 1:
        return names[0] if names else ""
    return ", ".join(names[:-1]) + " and " + names[-1]


def requested_stages(bank_stage: str | None) -> set[str] | None:
    """The loan against property checklist stages asked of the customer at a bank stage, from
    config/app.yaml `lap_request_stages`; None (every stage) when none is configured for it."""
    config = load_app_config()
    stages = config.get("lap_request_stages") or {}
    stage = bank_stage or (config.get("bank_stages") or {}).get("default")
    return set(stages[stage]) if stage in stages else None


def build(conn: sqlite3.Connection, root: Path, case_id: str) -> list[dict]:
    return _build(conn, root, case_id)[0]


def _build(conn: sqlite3.Connection, root: Path, case_id: str) -> tuple[list[dict], dict[str, str]]:
    """The items the case asks for now, and (loan against property only) each checklist item's status."""
    case = cases.get_case(conn, case_id)
    if case is None:
        return [], {}
    lap = case.product == LAP_PRODUCT
    asked = requested_stages(case.bank_stage) if lap else None
    phr = _phrasing()
    out: list[dict] = []

    def add(group: str, text: str, source_kind: str, source_ref: str, evidence: list[dict] | None = None) -> None:
        out.append(
            {
                "id": stable_id("Q", case_id, source_kind, source_ref),
                "case_id": case_id,
                "grp": group,
                "text": text,
                "source_kind": source_kind,
                "source_ref": source_ref,
                "evidence": json.dumps(evidence or []),
            }
        )

    # Checklist: missing items and deficiencies (F-13).
    _, results = completeness.evaluate(conn, root, case)
    for r in results:
        # Loan against property: only items of a stage the case has reached are asked for (L-14.3).
        in_stage = asked is None or r.state.stage in asked
        if r.state.status == "missing" and r.missing_request and in_stage:
            add("documents_needed", phr["missing"].format(request=r.missing_request), "checklist", r.item.id)
        for d in r.deficiencies:
            ref = f"{r.item.id}:{d.code}"
            if d.kind == "gap":
                if not in_stage:
                    continue
                add("documents_needed", phr["gap"].format(request=d.request), "checklist", ref, d.evidence)
            elif d.kind == "outdated":
                text = phr["outdated"].format(name=d.name, max_age_days=d.extra["max_age_days"], date=d.extra["date"])
                add("documents_to_redo", text, "checklist", ref, d.evidence)
            else:
                add("documents_to_redo", phr["redo"].format(name=d.name, deficiency=d.request), "checklist", ref,
                    d.evidence)

    # Required fields no document received supplies (F-13.6), with what cannot be worked out without them.
    # A loan against property case asks for its own, each naming the applicant or the property, in the words of
    # config/lap_required_fields.yaml (L-11, L-13.3).
    if lap:
        from .lap import required_fields as lap_required

        for lap_gap in lap_required.gaps(conn, root, case):
            add("clarifications", lap_gap.query, "required_field", lap_gap.field)
    if case.as_of and not lap:
        from datetime import date

        from . import pending

        for gap in pending.required_gaps(conn, root, case_id, date.fromisoformat(case.as_of[:10])):
            stops = phr["required_field_stops"].format(stops=_join_names(list(gap.stops))) if gap.stops else ""
            add("clarifications", phr["required_field"].format(field=gap.label, stops=stops), "required_field", gap.field)

    # Quality exceptions (F-07.4): the configured re-scan request.
    reason_text = reader.reason_codes(root)
    types = {t.id: t for t in reader.load_document_types(root).types}
    for item in conn.execute(
        "SELECT * FROM review_items WHERE case_id = ? AND kind = 'quality' AND status = 'open' ORDER BY created_at",
        (case_id,),
    ).fetchall():
        detail = json.loads(item["detail"] or "{}")
        codes = detail.get("reason_codes") or ([detail["reason_code"]] if detail.get("reason_code") else [])
        request = " ".join(reason_text[c] for c in codes if c in reason_text) or reason_text.get("ocr_floor", "")
        label, evidence = _subject(conn, detail, types)
        add("documents_to_redo", phr["quality"].format(document=label, request=request), "quality", item["ref"],
            evidence)

    # Label mismatches (F-10.1), one per file.
    seen_files: set[str] = set()
    for doc in conn.execute(
        """SELECT d.*, f.original_name, f.archive_path, f.label_hint FROM documents d JOIN files f ON f.id = d.file_id
           WHERE d.case_id = ? AND d.label_mismatch = 1 AND d.status NOT IN ('duplicate', 'superseded')
           ORDER BY d.created_at, d.id""",
        (case_id,),
    ).fetchall():
        if doc["file_id"] in seen_files:
            continue
        seen_files.add(doc["file_id"])
        in_file = conn.execute(
            """SELECT d.* FROM documents d WHERE d.file_id = ? AND d.status NOT IN ('duplicate', 'superseded')""",
            (doc["file_id"],),
        ).fetchall()
        from .pipeline import effective_types

        content = _join_names([types[t].name for d in in_file for t in effective_types(d) if t in types])
        label = _join_names(sorted({types[t].name for t in hint_types(doc["label_hint"], case_product(conn, case_id)) if t in types}))
        text = phr["label"].format(file=doc["original_name"], label=label.lower(), content=content.lower())
        add("clarifications", text, "label", f"file:{doc['file_id']}", [{"document_id": doc["id"], "page": doc["page_from"]}])

    # Party flags (F-10.3) still open. On a loan against property case the documents of one file
    # that match no applicant give one line, with each document as evidence, not one per document.
    party_line: dict[str, dict] = {}
    for item in conn.execute(
        "SELECT * FROM review_items WHERE case_id = ? AND kind = 'party' AND status = 'open' ORDER BY created_at",
        (case_id,),
    ).fetchall():
        detail = json.loads(item["detail"] or "{}")
        doc = conn.execute(
            """SELECT d.*, f.original_name, f.label_hint FROM documents d JOIN files f ON f.id = d.file_id
               WHERE d.id = ?""",
            (detail.get("document_id"),),
        ).fetchone()
        if doc is None:
            continue
        from .pipeline import effective_types

        content = _join_names([types[t].name for t in effective_types(doc) if t in types]).lower()
        evidence = [{"document_id": doc["id"], "page": doc["page_from"]}]
        if detail.get("flag") == "conflict":
            party = conn.execute("SELECT name FROM parties WHERE id = ?", (doc["party_id"],)).fetchone()
            text = phr["party_conflict"].format(
                file=doc["original_name"],
                label_party=detail.get("label_party") or "another person",
                party=party["name"] if party else "",
            )
        elif detail.get("flag") == "refiled":
            party = conn.execute("SELECT name FROM parties WHERE id = ?", (doc["party_id"],)).fetchone()
            text = phr["party_refiled"].format(
                file=doc["original_name"],
                label_party=detail.get("label_party") or "another person",
                party=party["name"] if party else "",
            )
        else:
            text = phr["party_unmatched"].format(file=doc["original_name"], content=content)
        if lap and text in party_line:
            first = party_line[text]
            first["evidence"] = json.dumps(json.loads(first["evidence"]) + evidence)
            continue
        add("clarifications", text, "party", item["ref"], evidence)
        if lap:
            party_line[text] = out[-1]

    # Cross-check failures that need the customer's explanation (F-19.5),
    # unless a person has found the flag not valid.
    waived = {
        r["ref"]
        for r in conn.execute(
            "SELECT ref FROM review_items WHERE case_id = ? AND kind = 'finding' AND decision = 'waive'", (case_id,)
        )
    }
    running = {r.id for r in reader.load_crosschecks(root).rules_for(case.product)} if lap else None
    for f in conn.execute(
        "SELECT * FROM findings WHERE case_id = ? AND outcome = 'fail' AND query IS NOT NULL ORDER BY rule_id, id",
        (case_id,),
    ).fetchall():
        if f"finding:{f['id']}" in waived:
            continue
        # A finding stored before its rule stopped running for this product asks nothing.
        if running is not None and f["rule_id"] not in running:
            continue
        sides = json.loads(f["sides"] or "[]")
        evidence = [e for s in sides for e in (s.get("evidence") or [])[:1]]
        add("clarifications", f["query"], "finding", f["rule_id"] + ":" + f["id"], evidence)

    # What a reviewer asked for, from a check that could not run, until the check completes.
    from . import xv

    for ref, text in xv.requests_for_queries(conn, case_id):
        if running is None or ref.split(":")[0] in running:
            add("documents_needed", text, "finding", ref)
    # Data asked for from the draft CAM (F-23), as the analyst worded it.
    for ref, text in cam_review.requests_for_queries(conn, case_id):
        add("clarifications", text, "cam", ref)
    return out, {r.state.item_id: r.state.status for r in results} if lap else {}


def _subject(conn: sqlite3.Connection, detail: dict, types: dict) -> tuple[str, list[dict]]:
    if detail.get("document_id"):
        doc = conn.execute(
            "SELECT d.*, f.original_name FROM documents d JOIN files f ON f.id = d.file_id WHERE d.id = ?",
            (detail["document_id"],),
        ).fetchone()
        if doc is not None:
            from .pipeline import effective_types

            names = [types[t].name for t in effective_types(doc) if t in types]
            pages = f"p{doc['page_from']}" + (f"-{doc['page_to']}" if doc["page_to"] != doc["page_from"] else "")
            label = (names[0] + f" ({doc['original_name']} {pages})") if names else f"{doc['original_name']} {pages}"
            return label, [{"document_id": doc["id"], "page": doc["page_from"]}]
    if detail.get("file_id"):
        f = conn.execute("SELECT original_name FROM files WHERE id = ?", (detail["file_id"],)).fetchone()
        if f is not None:
            return f["original_name"], []
    return "A document", []


def _closed_as(case: sqlite3.Row | None, row: sqlite3.Row, checklist: dict[str, str], running: set[str],
               required: frozenset[str] = frozenset()) -> int:
    """How an item that is no longer asked is kept: `NO_LONGER_NEEDED` when a loan against property
    item dropped out because it does not apply (its checklist item is not on the case's checklist, or
    is not asked for at its stage; its rule does not run for the product; its required field is no longer
    asked of anyone on the case, `required`), otherwise `RESOLVED`. Business banking items are always resolved."""
    if case is None or case["product"] != LAP_PRODUCT:
        return RESOLVED
    ref = row["source_ref"]
    if row["source_kind"] == "checklist":
        owner = max((i for i in checklist if ref == i or ref.startswith(i + ":")), key=len, default=None)
        return RESOLVED if owner is not None and checklist[owner] != "missing" else NO_LONGER_NEEDED
    if row["source_kind"] == "finding":
        return RESOLVED if ref.split(":")[0] in running else NO_LONGER_NEEDED
    if row["source_kind"] == "required_field":
        return RESOLVED if ref in required else NO_LONGER_NEEDED
    return RESOLVED


def refresh(conn: sqlite3.Connection, root: Path, case_id: str) -> None:
    items, checklist = _build(conn, root, case_id)
    desired = {q["id"]: q for q in items}
    case = conn.execute("SELECT product FROM cases WHERE id = ?", (case_id,)).fetchone()
    lap = case is not None and case["product"] == LAP_PRODUCT
    running = {r.id for r in reader.load_crosschecks(root).rules_for(LAP_PRODUCT)} if lap else set()
    if lap:
        from .lap import required_fields as lap_required

        required = frozenset(lap_required.applicable(conn, case_id))
    else:
        required = frozenset()
    conn.execute("BEGIN IMMEDIATE")
    try:
        existing = {r["id"]: r for r in conn.execute("SELECT * FROM query_items WHERE case_id = ?", (case_id,))}
        for q in desired.values():
            if q["id"] in existing:
                conn.execute(
                    "UPDATE query_items SET grp = :grp, text = :text, evidence = :evidence, resolved = 0 WHERE id = :id",
                    q,
                )
            else:
                conn.execute(
                    """INSERT INTO query_items (id, case_id, grp, text, source_kind, source_ref, evidence, resolved)
                       VALUES (:id, :case_id, :grp, :text, :source_kind, :source_ref, :evidence, 0)""",
                    q,
                )
        # A loan against property party line merged into its file's line (the same request, still
        # open) is removed rather than shown as closed.
        open_party = {q["text"] for q in desired.values() if q["source_kind"] == "party"} if lap else set()
        for qid, row in existing.items():
            if qid in desired:
                continue
            if row["source_kind"] == "party" and row["text"] in open_party:
                conn.execute("DELETE FROM query_items WHERE id = ?", (qid,))
                continue
            conn.execute("UPDATE query_items SET resolved = ? WHERE id = ?",
                         (_closed_as(case, row, checklist, running, required), qid))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise

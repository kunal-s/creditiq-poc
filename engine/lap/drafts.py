"""Loan against property: a form saved before the case exists (L-02.4).

A draft has no case ID and no checklist, and holds no files: it is the form's values as they stood, for the
person who saved it, who can list, reopen, replace and delete their own. Nothing is checked beyond what keeps
the store sound (a field the form has, text of a sane length, only the last four digits of an Aadhaar number,
a bounded size); the form's own checks run when the case is created (engine/lap/intake.py). Nothing here
touches a case, the case numbers or the duplicate check.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from ..contracts import LapDraft, LapDraftBody, LapDraftSummary, LapRow
from ..contracts.lap_extras import DRAFT_MAX_BYTES
from ..db import log_decision, transaction
from .config import LapConfig, load_lap_config
from .intake import AADHAAR_LAST4, TEXT_MAX_CHARS

MESSAGE_PATH_MAX = 80
MESSAGE_PATHS_MAX = 300


class DraftRefused(ValueError):
    """The draft cannot be stored; the message says why."""


class DraftNotFound(LookupError):
    """No such draft among this person's own."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _check_values(config: LapConfig, section_id: str, values: dict, where: str) -> None:
    fields = {f.id: f for f in config.section(section_id).fields}
    for name, value in values.items():
        field = fields.get(name)
        if field is None:
            raise DraftRefused(f"{where}.{name} is not a field of this form")
        if isinstance(value, str) and len(value) > TEXT_MAX_CHARS:
            raise DraftRefused(f"{where}.{name} is longer than {TEXT_MAX_CHARS} characters")
        if field.kind == "aadhaar_last4" and value not in (None, "") and not AADHAAR_LAST4.fullmatch(str(value)):
            raise DraftRefused(f"{where}.{name} must be the last four digits of the Aadhaar number only")


def _check(config: LapConfig, body: LapDraftBody) -> None:
    _check_values(config, "loan", body.loan, "loan")
    for section_id, rows in (("applicants", body.applicants), ("properties", body.properties)):
        section = config.section(section_id)
        if len(rows) > section.max_rows:
            raise DraftRefused(f"{section_id} holds at most {section.max_rows} rows")
        keys = [r.key for r in rows]
        if len(keys) != len(set(keys)):
            raise DraftRefused(f"{section_id} has a row key used twice")
        for index, row in enumerate(rows):
            _check_values(config, section_id, row.values, f"{section_id}[{index}]")
    if len(body.message_fields) > MESSAGE_PATHS_MAX or any(len(p) > MESSAGE_PATH_MAX for p in body.message_fields):
        raise DraftRefused("message_fields holds form paths only")
    if len(json.dumps(_stored(body))) > DRAFT_MAX_BYTES:
        raise DraftRefused("the draft is too large to keep")


def _stored(body: LapDraftBody) -> dict:
    return {"loan": body.loan, "applicants": [r.model_dump() for r in body.applicants],
            "properties": [r.model_dump() for r in body.properties], "message_fields": body.message_fields}


def _title(body: LapDraftBody) -> str:
    """What the list shows: the title given, else the main applicant's name; empty when neither is known."""
    if body.title and body.title.strip():
        return body.title.strip()
    name = body.applicants[0].values.get("name") if body.applicants else None
    return name.strip() if isinstance(name, str) else ""


def _draft(row: sqlite3.Row) -> LapDraft:
    form = json.loads(row["form"])
    return LapDraft(id=row["id"], title=row["title"], created_at=row["created_at"], updated_at=row["updated_at"],
                    loan=form["loan"], applicants=[LapRow.model_validate(r) for r in form["applicants"]],
                    properties=[LapRow.model_validate(r) for r in form["properties"]],
                    message_fields=form["message_fields"])


def _owned(conn: sqlite3.Connection, owner: str, draft_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM lap_drafts WHERE id = ? AND owner = ?", (draft_id, owner)).fetchone()
    if row is None:
        raise DraftNotFound(f"no draft {draft_id!r}")
    return row


def save(conn: sqlite3.Connection, owner: str, body: LapDraftBody, draft_id: str | None = None,
         config: LapConfig | None = None) -> LapDraft:
    """A new draft, or (with an id of the owner's own) the draft replaced."""
    _check(config or load_lap_config(), body)
    now = _now()
    with transaction(conn):
        if draft_id is None:
            draft_id = f"DRAFT-{uuid.uuid4().hex[:10].upper()}"
            conn.execute("INSERT INTO lap_drafts (id, owner, title, form, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (draft_id, owner, _title(body), json.dumps(_stored(body)), now, now))
            action = "lap.draft.saved"
        else:
            _owned(conn, owner, draft_id)
            conn.execute("UPDATE lap_drafts SET title = ?, form = ?, updated_at = ? WHERE id = ?",
                         (_title(body), json.dumps(_stored(body)), now, draft_id))
            action = "lap.draft.replaced"
        # The log names the draft only: never a name, a PAN or an amount.
        log_decision(conn, at=now, actor=owner, case_id=None, action=action, detail=json.dumps({"draft_id": draft_id}))
    return _draft(_owned(conn, owner, draft_id))


def get(conn: sqlite3.Connection, owner: str, draft_id: str) -> LapDraft:
    return _draft(_owned(conn, owner, draft_id))


def list_mine(conn: sqlite3.Connection, owner: str) -> list[LapDraftSummary]:
    """The owner's drafts, the most recently saved first."""
    out = []
    for row in conn.execute("SELECT * FROM lap_drafts WHERE owner = ? ORDER BY updated_at DESC, id", (owner,)):
        amount = json.loads(row["form"])["loan"].get("loan_amount_inr")
        out.append(LapDraftSummary(id=row["id"], title=row["title"], updated_at=row["updated_at"],
                                   amount_inr=amount if isinstance(amount, int) and not isinstance(amount, bool) else None))
    return out


def delete(conn: sqlite3.Connection, owner: str, draft_id: str) -> None:
    with transaction(conn):
        _owned(conn, owner, draft_id)
        conn.execute("DELETE FROM lap_drafts WHERE id = ?", (draft_id,))
        log_decision(conn, at=_now(), actor=owner, case_id=None, action="lap.draft.deleted",
                     detail=json.dumps({"draft_id": draft_id}))

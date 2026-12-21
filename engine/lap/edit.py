"""Loan against property: changes to a case after it was created (docs/lap-functional-requirements.md
L-03.7, L-06.7; test plan TC-L22).

Every change is checked by the same rules as creation: the case's whole form, with the change made, goes
through `intake.validate`, so nothing here repeats a rule (a profile that hides a field, a PAN that is not
a PAN, a second main applicant, an owner who is not on the case). A change that fails leaves the case as
it was. One that passes, in one transaction:

- writes the rows it changes, and the case row the screens read when the main applicant or the loan
  changed;
- keeps the keys of the rows it does not touch (a1, a2, p1 ...), so documents attributed to an applicant
  stay attributed; a new row takes the next key, and a key once used is never used again;
- records who, when, why and what changed (each value before and after; a PAN and an Aadhaar number only
  masked) in the decision log.

The checklist is derived from these tables every time it is read (engine/lap/checklist.py), so it follows
the change: items of a removed applicant leave it, items that no longer apply are listed as not
applicable, and documents received are never deleted: a document of a removed applicant waits, unattributed,
for a person. The query list is refreshed by the caller (pipeline.refresh_case). Read-only toward the
configuration: never imports the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone

from ..contracts import FormValue, HeaderField, LapCaseCreate, LapCaseDetail, LapRow
from ..db import log_decision, transaction
from .config import MAIN_ROLE, NON_INDIVIDUAL, LapConfig, load_lap_config
from .intake import Clean, LapRefused, validate
from .labels import mask_identifier
from .read import lap_case

APPLICANT_KEY = "a{n}"
MASKED_FIELDS = ("pan", "aadhaar_last4")
ACTIONS = {
    "applicant_changed": "lap.applicant.changed",
    "applicant_added": "lap.applicant.added",
    "applicant_removed": "lap.applicant.removed",
    "property_changed": "lap.property.changed",
    "loan_changed": "lap.loan.changed",
}
LOGGED_KEY_ACTIONS = tuple(ACTIONS[k] for k in ("applicant_changed", "applicant_added", "applicant_removed"))

CANNOT_REMOVE_MAIN = "the applicant cannot be removed; every case has one"


class LapEditError(ValueError):
    """The change cannot be made. `missing` is True when the case, applicant or property is not there."""

    def __init__(self, message: str, *, missing: bool = False) -> None:
        self.missing = missing
        super().__init__(message)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _form(conn: sqlite3.Connection, case_id: str) -> LapCaseDetail:
    detail = lap_case(conn, case_id)
    if detail is None:
        raise LapEditError(f"case {case_id!r} has no loan against property form", missing=True)
    return detail


def _candidate(detail: LapCaseDetail, *, loan: dict[str, FormValue] | None = None,
               applicants: list[LapRow] | None = None, properties: list[LapRow] | None = None) -> LapCaseCreate:
    return LapCaseCreate(
        loan=loan if loan is not None else dict(detail.loan),
        applicants=applicants if applicants is not None else [LapRow(key=a.key, values=a.values)
                                                              for a in detail.applicants],
        properties=properties if properties is not None else [LapRow(key=p.key, values=p.values)
                                                              for p in detail.properties],
    )


def _checked(config: LapConfig, body: LapCaseCreate, *, row: tuple[str, int] | None = None) -> Clean:
    """The form validated as creation does. Problems in the changed row are named by its field, under
    `values.` (the screen shows them beside the field), the others by their path in the form."""
    try:
        return validate(config, body)
    except LapRefused as e:
        if row is None:
            raise
        prefix = f"{row[0]}[{row[1]}]."
        rename = (lambda path: "values." + path[len(prefix):] if path.startswith(prefix) else path)
        raise LapRefused([rename(m) for m in e.missing],
                         [{"field": rename(i["field"]), "reason": i["reason"]} for i in e.invalid]) from e


# --- What the decision log keeps ---


def _shown(name: str, value: FormValue) -> FormValue:
    """A value as the log keeps it: a PAN or an Aadhaar number masked, never in full."""
    if name in MASKED_FIELDS and isinstance(value, str):
        return mask_identifier(value)
    return value


def _changes(before: dict[str, FormValue], after: dict[str, FormValue]) -> dict[str, dict[str, FormValue]]:
    return {name: {"before": _shown(name, before.get(name)), "after": _shown(name, after.get(name))}
            for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)}


def _log(conn: sqlite3.Connection, case_id: str, actor: str, action: str, reason: str, **detail: object) -> None:
    log_decision(conn, at=_now().isoformat(timespec="seconds"), actor=actor, case_id=case_id,
                 action=ACTIONS[action], detail=json.dumps({"reason": reason, **detail}))


def _keys_ever_used(conn: sqlite3.Connection, case_id: str) -> set[str]:
    """Applicant keys on the case now or named by a change logged on it: a key is never given twice."""
    keys = {r["key"] for r in conn.execute("SELECT key FROM lap_applicants WHERE case_id = ?", (case_id,))}
    marks = ", ".join("?" for _ in LOGGED_KEY_ACTIONS)
    for r in conn.execute(f"SELECT detail FROM decision_log WHERE case_id = ? AND action IN ({marks})",
                          (case_id, *LOGGED_KEY_ACTIONS)):
        key = json.loads(r["detail"]).get("key")
        if isinstance(key, str):
            keys.add(key)
    return keys


def _next_applicant_key(conn: sqlite3.Connection, case_id: str) -> str:
    numbers = [int(m.group(1)) for k in _keys_ever_used(conn, case_id) if (m := re.fullmatch(r"a(\d+)", k))]
    return APPLICANT_KEY.format(n=max(numbers, default=0) + 1)


# --- Writing the rows ---


def _write_applicant(conn: sqlite3.Connection, case_id: str, row: LapRow, *, seq: int | None = None) -> None:
    values = row.values
    columns = (values["name"], values["role"], values.get("profile"), values.get("pan"), json.dumps(values))
    if seq is None:
        conn.execute('UPDATE lap_applicants SET name = ?, role = ?, profile = ?, pan = ?, "values" = ? '
                     "WHERE case_id = ? AND key = ?", (*columns, case_id, row.key))
    else:
        conn.execute('INSERT INTO lap_applicants (name, role, profile, pan, "values", case_id, key, seq) '
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*columns, case_id, row.key, seq))


def _write_property(conn: sqlite3.Connection, case_id: str, row: LapRow) -> None:
    conn.execute('UPDATE lap_properties SET "values" = ? WHERE case_id = ? AND key = ?',
                 (json.dumps(row.values), case_id, row.key))


def _sync_borrower(conn: sqlite3.Connection, case_id: str, main: LapRow) -> None:
    """The case row the workbench reads follows the main applicant (as creation sets it)."""
    values = main.values
    constitution = values.get("constitution") if values.get("profile") == NON_INDIVIDUAL else None
    conn.execute("UPDATE cases SET borrower = ?, constitution = ?, pan = ?, gstin = ?, udyam = ? WHERE id = ?",
                 (values["name"], constitution or "unknown", values.get("pan"), values.get("gstin"),
                  values.get("udyam"), case_id))


def _text(value: FormValue) -> str | None:
    if value is None:
        return None
    return ", ".join(value) if isinstance(value, list) else str(value)


def _sync_loan(conn: sqlite3.Connection, case_id: str, loan: dict[str, FormValue]) -> None:
    header = {name: HeaderField(value=_text(value), proposed=None, source="person").model_dump()
              for name, value in loan.items()}
    conn.execute("UPDATE lap_cases SET loan = ? WHERE case_id = ?", (json.dumps(loan), case_id))
    conn.execute(
        "UPDATE cases SET case_type = ?, amount_inr = ?, application_id = ?, customer_id = ?, "
        "branch = COALESCE(?, branch), header = ? WHERE id = ?",
        (loan["case_type"], loan["loan_amount_inr"], _text(loan.get("application_id")),
         _text(loan.get("customer_id")), _text(loan.get("branch")), json.dumps(header), case_id),
    )


# --- The changes ---


def change_applicant(conn: sqlite3.Connection, case_id: str, key: str, values: dict[str, FormValue], *,
                     actor: str, reason: str, config: LapConfig | None = None) -> LapCaseDetail:
    """L-03.7: an applicant's profile, role, other income, or any other value of the row."""
    config = config or load_lap_config()
    detail = _form(conn, case_id)
    index = next((i for i, a in enumerate(detail.applicants) if a.key == key), None)
    if index is None:
        raise LapEditError(f"case {case_id!r} has no applicant {key!r}", missing=True)
    rows = [LapRow(key=a.key, values=a.values) for a in detail.applicants]
    rows[index] = LapRow(key=key, values=values)
    clean = _checked(config, _candidate(detail, applicants=rows), row=("applicants", index))
    new = clean.applicants[index]
    old = detail.applicants[index]
    with transaction(conn):
        _write_applicant(conn, case_id, new)
        if index == 0:
            _sync_borrower(conn, case_id, new)
        _log(conn, case_id, actor, "applicant_changed", reason, key=key, name=new.values["name"],
             changed=_changes(old.values, new.values))
    return _form(conn, case_id)


def add_applicant(conn: sqlite3.Connection, case_id: str, values: dict[str, FormValue], *, actor: str,
                  reason: str, config: LapConfig | None = None) -> LapCaseDetail:
    """L-03.7: a co-applicant or guarantor, under the next key."""
    config = config or load_lap_config()
    detail = _form(conn, case_id)
    key = _next_applicant_key(conn, case_id)
    rows = [LapRow(key=a.key, values=a.values) for a in detail.applicants] + [LapRow(key=key, values=values)]
    clean = _checked(config, _candidate(detail, applicants=rows), row=("applicants", len(rows) - 1))
    new = clean.applicants[-1]
    with transaction(conn):
        _write_applicant(conn, case_id, new, seq=len(rows))
        _log(conn, case_id, actor, "applicant_added", reason, key=key, name=new.values["name"],
             added={name: _shown(name, v) for name, v in sorted(new.values.items())})
    return _form(conn, case_id)


def remove_applicant(conn: sqlite3.Connection, case_id: str, key: str, *, actor: str, reason: str,
                     config: LapConfig | None = None) -> LapCaseDetail:
    """L-03.7: a co-applicant or guarantor taken off. The main applicant cannot be. Property owners lists
    drop the key. Documents are not touched: each stays on the case, and one that matched this person
    waits for a person to attribute it."""
    config = config or load_lap_config()
    detail = _form(conn, case_id)
    gone = next((a for a in detail.applicants if a.key == key), None)
    if gone is None:
        raise LapEditError(f"case {case_id!r} has no applicant {key!r}", missing=True)
    if gone.role == MAIN_ROLE:
        raise LapEditError(CANNOT_REMOVE_MAIN)
    kept = [LapRow(key=a.key, values=a.values) for a in detail.applicants if a.key != key]
    places = [LapRow(key=p.key, values={**p.values, **({"owners": [o for o in p.values["owners"] if o != key]}
                                                      if isinstance(p.values.get("owners"), list) else {})})
              for p in detail.properties]
    clean = _checked(config, _candidate(detail, applicants=kept, properties=places))
    with transaction(conn):
        conn.execute("DELETE FROM lap_applicants WHERE case_id = ? AND key = ?", (case_id, key))
        for seq, row in enumerate(clean.applicants, start=1):
            conn.execute("UPDATE lap_applicants SET seq = ? WHERE case_id = ? AND key = ?", (seq, case_id, row.key))
        for old, new in zip(detail.properties, clean.properties):
            if old.values != new.values:
                _write_property(conn, case_id, new)
        _log(conn, case_id, actor, "applicant_removed", reason, key=key, name=gone.name, role=gone.role,
             removed={name: _shown(name, v) for name, v in sorted(gone.values.items())},
             owner_of=[p.key for p in detail.properties if key in (p.values.get("owners") or [])])
    return _form(conn, case_id)


def change_property(conn: sqlite3.Connection, case_id: str, key: str, values: dict[str, FormValue], *,
                    actor: str, reason: str, config: LapConfig | None = None) -> LapCaseDetail:
    """L-04: a property's values and its owners."""
    config = config or load_lap_config()
    detail = _form(conn, case_id)
    index = next((i for i, p in enumerate(detail.properties) if p.key == key), None)
    if index is None:
        raise LapEditError(f"case {case_id!r} has no property {key!r}", missing=True)
    rows = [LapRow(key=p.key, values=p.values) for p in detail.properties]
    rows[index] = LapRow(key=key, values=values)
    clean = _checked(config, _candidate(detail, properties=rows), row=("properties", index))
    new = clean.properties[index]
    with transaction(conn):
        _write_property(conn, case_id, new)
        _log(conn, case_id, actor, "property_changed", reason, key=key,
             changed=_changes(detail.properties[index].values, new.values))
    return _form(conn, case_id)


def change_loan(conn: sqlite3.Connection, case_id: str, loan: dict[str, FormValue], *, actor: str,
                reason: str, config: LapConfig | None = None) -> LapCaseDetail:
    """L-01.3: the loan's values, the case type among them."""
    config = config or load_lap_config()
    detail = _form(conn, case_id)
    clean = _checked(config, _candidate(detail, loan=loan))
    with transaction(conn):
        _sync_loan(conn, case_id, clean.loan)
        _log(conn, case_id, actor, "loan_changed", reason, changed=_changes(detail.loan, clean.loan))
    return _form(conn, case_id)

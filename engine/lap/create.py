"""Loan against property: create a case from its form (L-01.2, L-02, L-03, L-04).

One transaction: the duplicate check (L-02.3), the next LAP case number (a sequence of its own, so
business-banking numbers are not affected), the case row every screen reads, the form's values, and
`case.created` in the decision log. The log names the duplicates and the reason given for creating
anyway; it never holds a PAN or an Aadhaar number.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from ..cases import CaseError, get_case
from ..config import branch_for_label, find_user_by_id, option_default
from ..contracts import CaseDetail, CaseSummary, FormValue, HeaderField, LapCaseCreate
from ..db import log_decision, transaction
from . import PRODUCT
from .config import NON_INDIVIDUAL, LapConfig, load_lap_config
from .intake import Clean, validate

UNKNOWN_CONSTITUTION = "unknown"
#: Every property row is security offered for the loan, and the form needs at least one.
COLLATERAL_PRESENT = 1


class DuplicateLapCase(CaseError):
    """L-02.3: an applicant's PAN or the application ID is on another case, and no reason was given."""

    def __init__(self, duplicates: list[CaseSummary]) -> None:
        self.duplicates = duplicates
        ids = ", ".join(d.id for d in duplicates)
        super().__init__(f"another case has an applicant's PAN or this application ID ({ids}); "
                         "give duplicate_override_reason to create anyway")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def find_duplicates(conn: sqlite3.Connection, *, pans: list[str], application_id: str | None) -> list[CaseSummary]:
    """L-02.3: cases of either product with one of these PANs (the case's own, or any LAP applicant's)
    or this application ID, oldest first. Compared without regard to case or surrounding spaces."""
    pans = sorted({p.strip().upper() for p in pans if p and p.strip()})
    application_id = (application_id or "").strip().upper() or None
    clauses: list[str] = []
    args: list[str] = []
    if pans:
        marks = ", ".join("?" for _ in pans)
        clauses += [f"upper(pan) IN ({marks})", f"id IN (SELECT case_id FROM lap_applicants WHERE pan IN ({marks}))"]
        args += pans + pans
    if application_id:
        clauses.append("upper(application_id) = ?")
        args.append(application_id)
    if not clauses:
        return []
    rows = conn.execute(f"SELECT id FROM cases WHERE {' OR '.join(clauses)} ORDER BY created_at", args).fetchall()
    return [_summary(conn, row["id"]) for row in rows]


def _summary(conn: sqlite3.Connection, case_id: str) -> CaseSummary:
    detail = get_case(conn, case_id)
    assert detail is not None
    return CaseSummary.model_validate(detail.model_dump(include=set(CaseSummary.model_fields)))


def create_lap_case(conn: sqlite3.Connection, body: LapCaseCreate, *, created_by: str, config_version: str | None,
                    config: LapConfig | None = None) -> CaseDetail:
    """The case, created from a form that passes every check (intake.LapRefused otherwise)."""
    config = config or load_lap_config()
    clean = validate(config, body)
    reason = (body.duplicate_override_reason or "").strip() or None
    now = _now()
    with transaction(conn):
        pans = [str(row.values["pan"]) for row in clean.applicants if row.values.get("pan")]
        duplicates = find_duplicates(conn, pans=pans, application_id=_text(clean.loan.get("application_id")))
        if duplicates and reason is None:
            raise DuplicateLapCase(duplicates)
        case_id = _next_case_id(conn, config, now.year)
        _insert_case(conn, case_id, clean, config, created_by=created_by, now=now, config_version=config_version)
        _insert_form(conn, case_id, clean)
        log_decision(conn, at=now.isoformat(timespec="seconds"), actor=created_by, case_id=case_id,
                     action="case.created", detail=json.dumps(_log_detail(clean, config, config_version,
                                                                          duplicates, reason)))
    detail = get_case(conn, case_id)
    assert detail is not None
    return detail


def _next_case_id(conn: sqlite3.Connection, config: LapConfig, year: int) -> str:
    """The next number of the product's own sequence, skipping any already on a case (never reused)."""
    def case_id(n: int) -> str:
        return config.case_id_format.format(year=year, seq=n)

    row = conn.execute("SELECT last FROM case_seq_product WHERE product = ? AND year = ?", (PRODUCT, year)).fetchone()
    seq = (row["last"] if row else 0) + 1
    while conn.execute("SELECT 1 FROM cases WHERE id = ?", (case_id(seq),)).fetchone():
        seq += 1
    conn.execute(
        """INSERT INTO case_seq_product (product, year, last) VALUES (?, ?, ?)
           ON CONFLICT(product, year) DO UPDATE SET last = excluded.last""",
        (PRODUCT, year, seq),
    )
    return case_id(seq)


def _text(value: FormValue) -> str | None:
    if value is None:
        return None
    return ", ".join(value) if isinstance(value, list) else str(value)


def _insert_case(conn: sqlite3.Connection, case_id: str, clean: Clean, config: LapConfig, *, created_by: str,
                 now: datetime, config_version: str | None) -> None:
    """The case row the workbench and the case workspace read: the main applicant is the borrower."""
    loan, main = clean.loan, clean.applicants[0].values
    branch = loan.get("branch") or branch_for_label((find_user_by_id(created_by) or {}).get("branch"))
    constitution = main.get("constitution") if main.get("profile") == NON_INDIVIDUAL else None
    header = {name: HeaderField(value=_text(value), proposed=None, source="person").model_dump()
              for name, value in loan.items()}
    conn.execute(
        """INSERT INTO cases (id, borrower, constitution, facilities, amount_inr, pan, gstin, cin, udyam,
               collateral_present, channel, stage, as_of, created_by, created_at, config_version, header,
               product, case_type, application_id, customer_id, branch, bank_stage)
           VALUES (?, ?, ?, '[]', ?, ?, ?, NULL, ?, ?, ?, 'Intake', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            case_id, main["name"], constitution or UNKNOWN_CONSTITUTION, loan["loan_amount_inr"], main.get("pan"),
            main.get("gstin"), main.get("udyam"), COLLATERAL_PRESENT, config.channel, now.date().isoformat(),
            created_by, now.isoformat(timespec="seconds"), config_version, json.dumps(header), PRODUCT,
            loan["case_type"], _text(loan.get("application_id")), _text(loan.get("customer_id")), branch,
            option_default("bank_stages"),
        ),
    )


def _insert_form(conn: sqlite3.Connection, case_id: str, clean: Clean) -> None:
    """The form's values as it sent them, cleaned: each row whole, the PAN apart for the duplicate check."""
    conn.execute("INSERT INTO lap_cases (case_id, loan) VALUES (?, ?)", (case_id, json.dumps(clean.loan)))
    for seq, row in enumerate(clean.applicants, start=1):
        values = row.values
        conn.execute(
            """INSERT INTO lap_applicants (case_id, key, seq, name, role, profile, pan, "values")
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (case_id, row.key, seq, values["name"], values["role"], values.get("profile"), values.get("pan"),
             json.dumps(values)),
        )
    for seq, row in enumerate(clean.properties, start=1):
        conn.execute('INSERT INTO lap_properties (case_id, key, seq, "values") VALUES (?, ?, ?, ?)',
                     (case_id, row.key, seq, json.dumps(row.values)))


def _log_detail(clean: Clean, config: LapConfig, config_version: str | None, duplicates: list[CaseSummary],
                reason: str | None) -> dict:
    """What the decision log keeps of the creation: never a PAN or an Aadhaar number."""
    return {
        "channel": config.channel,
        "product": PRODUCT,
        "case_type": clean.loan["case_type"],
        "application_id": _text(clean.loan.get("application_id")),
        "customer_id": _text(clean.loan.get("customer_id")),
        "branch": clean.loan.get("branch"),
        "applicants": len(clean.applicants),
        "properties": len(clean.properties),
        "config_version": config_version,
        "duplicate_override_reason": reason,
        "duplicates": [d.id for d in duplicates],
    }

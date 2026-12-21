"""Helpers for the loan against property cross-check tests (tests/test_lap_crosschecks_*.py): a case, a run, and
the finding of one rule for one scope. Every name is fictional."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, crosschecks, db
from tests.test_lap_checklist import PAN_A, PAN_B, applicant, body, create
from tests.triangulation import add_doc, bank, months

__all__ = ["PAN_A", "PAN_B", "add_doc", "applicant", "bank", "emi_months", "months", "new_case", "run"]

PROPERTY_SCOPE = "Property 1 (Pune 411038)"


def new_case(client: TestClient, root: Path, applicants: list[dict], properties: list[dict] | None = None,
             case_type: str = "fresh", **loan) -> str:
    payload = body(applicants, properties, case_type)
    payload["loan"].update(loan)
    return create(client, payload, root)[1]


def run(root: Path, case_id: str) -> dict[tuple[str, str | None], dict]:
    """Every finding of the case, by (rule id, scope)."""
    conn = db.connect(root)
    try:
        found = crosschecks.run(conn, root, cases.get_case(conn, case_id))
    finally:
        conn.close()
    return {(f.rule_id, f.scope): f.model_dump() for f in found}


def emi_months(root: Path, case_id: str, narration: str, amount: int, *, last4: str = "1234",
               holder: str = "Meera Joshi") -> str:
    """A statement with the instalment debited in six months."""
    return bank(root, case_id, [{"date": f"{ym}-10", "description": narration, "debit": amount}
                                for ym in months((2026, 1), 6)], last4=last4, start="2026-01-01", end="2026-06-30",
                holder=holder)

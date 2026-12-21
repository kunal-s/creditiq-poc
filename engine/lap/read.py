"""Loan against property: what a case's form stored (L-02 to L-04)."""

from __future__ import annotations

import json
import sqlite3

from ..contracts import LapApplicant, LapCaseDetail, LapProperty
from .config import LapConfig, load_lap_config
from .labels import profile_label, role_label


def lap_case(conn: sqlite3.Connection, case_id: str, config: LapConfig | None = None) -> LapCaseDetail | None:
    """The loan, the applicants and the properties of a LAP case, in the form's order, each with the
    labels the screens show; None for any other case."""
    row = conn.execute("SELECT loan FROM lap_cases WHERE case_id = ?", (case_id,)).fetchone()
    if row is None:
        return None
    config = config or load_lap_config()
    applicants = [
        LapApplicant(key=r["key"], seq=r["seq"], name=r["name"], role=r["role"], profile=r["profile"],
                     values=json.loads(r["values"]), role_label=role_label(config, r["role"]),
                     profile_label=profile_label(config, r["profile"]))
        for r in conn.execute(
            'SELECT key, seq, name, role, profile, "values" FROM lap_applicants WHERE case_id = ? ORDER BY seq',
            (case_id,),
        )
    ]
    properties = [
        LapProperty(key=r["key"], seq=r["seq"], values=json.loads(r["values"]))
        for r in conn.execute('SELECT key, seq, "values" FROM lap_properties WHERE case_id = ? ORDER BY seq',
                              (case_id,))
    ]
    return LapCaseDetail(case_id=case_id, loan=json.loads(row["loan"]), applicants=applicants, properties=properties)

"""Loan against property: the party list a case's documents are attributed to (L-03.8).

A business-banking case builds its parties from the borrower, the promoters and the constitution
documents (engine/parties.py). A loan against property case's parties are its applicants, as the
form stored them in `lap_applicants`: each with a name, a role, a PAN and the last four digits of an
Aadhaar number where given. A document is attributed by PAN, then Aadhaar last four digits, then
normalised name within the `name_match` tolerance, as engine/lap/checklist.py attributes it; one
that matches no applicant is flagged (F-10.3). Read-only: nothing here writes.
"""

from __future__ import annotations

import json
import re
import sqlite3

from ..names import normalise_name
from ..util import stable_id

AADHAAR_FIELDS = ("aadhaar_last4", "aadhaar_number", "aadhaar", "id_number")
"""Where a document may carry an Aadhaar number, after its identity (only the last four digits are compared)."""
AADHAAR_LAST4 = 4


def last4(value: object) -> str | None:
    """The last four digits of an Aadhaar number (or of the four given), None when fewer are present."""
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-AADHAAR_LAST4:] if len(digits) >= AADHAAR_LAST4 else None


def applicant_parties(conn: sqlite3.Connection, case_id: str) -> list:
    """The case's applicants as parties, in the form's order; empty for a case with no LAP form."""
    from ..parties import _Party

    parties = []
    for row in conn.execute(
        'SELECT key, seq, name, role, pan, "values" FROM lap_applicants WHERE case_id = ? ORDER BY seq', (case_id,)
    ):
        if not normalise_name(row["name"]):
            continue
        values = json.loads(row["values"] or "{}")
        pan = str(row["pan"] or values.get("pan") or "").strip().upper() or None
        party = _Party(name=row["name"], role=row["role"], source=f"applicant:{row['key']}", pan=pan,
                       aadhaar_last4=last4(values.get("aadhaar_last4")))
        party.ord = len(parties)
        party.id = stable_id("PTY", case_id, row["key"])
        parties.append(party)
    return parties

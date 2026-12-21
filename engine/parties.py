"""The case's party set, KYC attribution and label checks (F-10).

- F-10.2 The party set is built from constitution documents (board
  resolution, partnership deed, GST registration persons), consumer bureau
  reports and the application message; each party carries its source.
- F-10.3 Personal documents are attributed by PAN or DIN first, then by
  normalised name (tolerance `name_match`). A document whose file label names
  a different party is re-filed under the matching party and flagged; one
  that matches no party is flagged as possibly not belonging to the case.
  Both flags are party review items (F-10.5: a person confirms or overrides).
- F-10.1 The label hint (file name and folders) is compared with the
  classified type; a disagreement sets `label_mismatch`. The hint never
  feeds classification.

Rebuilt from the stored documents every time, so the result depends only on
the case's documents and person decisions, never on processing order.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import intake
from .config import ProductConfig, load_app_config
from .config import product as product_config
from .configstore import reader
from .configstore.schema import PartyList
from .contracts import Party
from .lap import PRODUCT as LAP_PRODUCT
from .names import normalise_name, similarity, tokens
from .identifiers import validate_din, validate_pan_format
from .review_items import close_item, raise_item
from .util import stable_id

_CELL = re.compile(r"^(\w+)\[(\d+)\]\.(\w+)$")
_ITEM = re.compile(r"^(\w+)\[(\d+)\]$")


def party_list_spec(type_def) -> PartyList | None:
    """The people a document type names (config/document_types.yaml `party_list`), or None."""
    return type_def.party_list if type_def is not None else None


def party_entries(fields: dict[str, tuple[object, int | None]], spec: PartyList) -> list[dict]:
    """The people listed in a document's fields: name, and DIN, PAN and designation where printed."""
    if spec.name_key:
        out = []
        for row in table_rows(fields, spec.field):
            name = row.get(spec.name_key, (None, None))
            if name[0]:
                out.append({"name": str(name[0]), "page": name[1],
                            "din": _ident(row.get(spec.din_key)) if spec.din_key else None,
                            "pan": _ident(row.get(spec.pan_key)) if spec.pan_key else None,
                            "designation": row.get(spec.designation_key, (None, None))[0] if spec.designation_key else None})
        return out
    items = []
    for key, (value, page) in fields.items():
        m = _ITEM.match(key)
        if m and m[1] == spec.field and value:
            items.append((int(m[2]), {**_listed(str(value)), "page": page}))
    entries = [e for _, e in sorted(items, key=lambda p: p[0])]
    if spec.din_field:
        found = []
        for key, pair in fields.items():
            m = _ITEM.match(key)
            if m and m[1] == spec.din_field:
                found.append((int(m[2]), _ident(pair)))
        dins = [din for _, din in sorted(found, key=lambda p: p[0])]
        if len(dins) == len(entries):  # one per name, or none are trusted
            for entry, din in zip(entries, dins):
                entry["din"] = din or entry["din"]
    return entries


_DIN = re.compile(r"\bDIN\b\W{0,4}(\d{8})\b", re.IGNORECASE)
_PAN = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")


def _listed(text: str) -> dict:
    """A person in a list of names, with the identifiers the item prints by their own names and forms (a DIN, a PAN).
    The text stays as printed: what else an item carries ("Mr. A B C, Managing Director") is told apart by matching
    it against the case's other parties (_contains), not by a list of titles or designations."""
    din, pan = _DIN.search(text), _PAN.search(text)
    return {"name": text.strip(), "din": din[1] if din and validate_din(din[1]) else None,
            "pan": pan[1] if pan and validate_pan_format(pan[1]) else None, "designation": None}


def _contains(longer: str, shorter: str) -> bool:
    """Whether every word of one name (two words or more) is in the other: the same person, named once alone and once
    with what a list printed around the name."""
    a, b = tokens(longer), tokens(shorter)
    return len(b) >= 2 and len(b) < len(a) and set(b) <= set(a)


@dataclass
class _Party:
    name: str
    role: str
    source: str
    pan: str | None = None
    din: str | None = None
    aadhaar_last4: str | None = None
    ord: int = 0
    id: str = ""
    kyc: list[str] = field(default_factory=list)


def name_tolerance(root: Path) -> float:
    try:
        for t in reader.load_tolerances(root).tolerances:
            if t.key == "name_match":
                return float(t.value)
    except reader.NoPublishedConfig:
        pass
    return 0.85


def _role_from_designation(designation: str | None, default: str | None) -> str:
    text = (designation or "").lower()
    for word, role in (("director", "director"), ("managing", "director"), ("partner", "partner"),
                       ("proprietor", "proprietor"), ("guarantor", "guarantor")):
        if word in text:
            return role
    return default or "promoter"


def field_map(conn: sqlite3.Connection, document_id: str) -> dict[str, tuple[object, int | None]]:
    """field -> (effective value, page): a correction wins over the read value."""
    out: dict[str, tuple[object, int | None]] = {}
    # The page is read from the evidence by SQLite: decoding each field's whole evidence (its boxes) in Python
    # only to take its page made a case's readiness cost a second or more.
    for row in conn.execute(
        """SELECT field, value, corrected_value, status,
                  CASE WHEN evidence IS NULL OR evidence = '' THEN NULL ELSE json_extract(evidence, '$.page') END AS page
           FROM field_values WHERE document_id = ?""",
        (document_id,),
    ):
        value = json.loads(row["value"]) if row["value"] is not None else None
        if row["status"] == "corrected" and row["corrected_value"] is not None:
            value = json.loads(row["corrected_value"])
        out[row["field"]] = (value, row["page"])
    return out


def table_rows(fields: dict[str, tuple[object, int | None]], table: str) -> list[dict[str, tuple[object, int | None]]]:
    rows: dict[int, dict] = {}
    for name, value in fields.items():
        m = _CELL.match(name)
        if m and m[1] == table:
            rows.setdefault(int(m[2]), {})[m[3]] = value
    return [rows[i] for i in sorted(rows)]


def _active_documents(conn: sqlite3.Connection, case_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT d.*, f.label_hint, f.original_name, f.archive_path FROM documents d JOIN files f ON f.id = d.file_id
           WHERE d.case_id = ? AND d.status NOT IN ('duplicate', 'superseded') ORDER BY d.created_at, d.id""",
        (case_id,),
    ).fetchall()


def _types(row: sqlite3.Row) -> list[str]:
    from .pipeline import effective_types

    return effective_types(row)


def build_party_set(conn: sqlite3.Connection, root: Path, case_id: str) -> list[_Party]:
    tol = name_tolerance(root)
    case = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if case["product"] == LAP_PRODUCT:
        # A loan against property case's parties are its applicants (L-03.8), not a borrower and promoters.
        from .lap.parties import applicant_parties

        return applicant_parties(conn, case_id)
    header = json.loads(case["header"] or "{}")
    parties: list[_Party] = []

    def add(p: _Party) -> None:
        if not normalise_name(p.name):
            return
        for q in parties:
            same = (p.pan and q.pan and p.pan == q.pan) or (p.din and q.din and p.din == q.din)
            differ = (p.pan and q.pan and p.pan != q.pan) or (p.din and q.din and p.din != q.din)
            people = q.role != "borrower" and p.role != "borrower"
            if same or people and not differ and (similarity(p.name, q.name) >= tol or _contains(p.name, q.name)
                                                  or _contains(q.name, p.name)):
                if _contains(q.name, p.name):
                    q.name = p.name               # the name alone, not the list item it was printed in
                q.pan = q.pan or p.pan
                q.din = q.din or p.din
                if q.role == "promoter" and p.role != "promoter":
                    q.role = p.role
                return
        p.ord = len(parties)
        parties.append(p)

    borrower_source = (header.get("borrower") or {}).get("source") or "person"
    borrower = _Party(name=case["borrower"], role="borrower", source=borrower_source, pan=case["pan"])
    add(borrower)
    _add_intake_people(case, borrower, add, tol)

    type_defs = {t.id: t for t in reader.load_document_types(root).types}
    for doc in _active_documents(conn, case_id):
        fields = None
        for type_id in _types(doc):
            spec = party_list_spec(type_defs.get(type_id))
            if spec is None:
                continue
            fields = fields if fields is not None else field_map(conn, doc["id"])
            for entry in party_entries(fields, spec):
                add(_Party(name=entry["name"], role=_role_from_designation(entry["designation"], spec.role),
                           source=f"document:{doc['id']}:p{entry['page'] or doc['page_from']}",
                           pan=entry["pan"], din=entry["din"]))

    promoters = header.get("promoters") or {}
    if promoters.get("value"):
        for name in str(promoters["value"]).split(";"):
            add(_Party(name=name.strip(), role="promoter", source=promoters.get("source") or "person"))

    _assign_ids(parties, case_id)
    return parties


def _assign_ids(parties: list[_Party], case_id: str) -> None:
    """Each party's id, from its name. Two people of one name are kept apart when their PANs or DINs differ: the
    first keeps the id of the name, so what refers to it stays put, and each later one adds its identifiers (and,
    if those match too, its place)."""
    taken: set[str] = set()
    for p in parties:
        pid = stable_id("PTY", case_id, normalise_name(p.name))
        if pid in taken:
            pid = stable_id("PTY", case_id, normalise_name(p.name), p.pan or "", p.din or "")
        if pid in taken:
            pid = stable_id("PTY", case_id, normalise_name(p.name), p.pan or "", p.din or "", p.ord)
        taken.add(pid)
        p.id = pid


def _add_intake_people(case: sqlite3.Row, borrower: _Party, add, tol: float) -> None:
    """The people the intake form names, as parties with the form as their source. A loan against property
    made to its primary applicant is one party, the borrower, whose own KYC is asked for and to whom personal
    documents are attributed (the primary role); a borrower of another name (a business) keeps its own
    party, and the applicant has theirs."""
    for person in intake_people(_case_product(case), json.loads(case["intake_groups"] or "{}")):
        if person["primary"] and similarity(person["name"], borrower.name) >= tol:
            borrower.role = person["role"]
            borrower.pan = borrower.pan or person["pan"]
            continue
        add(_Party(name=person["name"], role=person["role"], source="intake", pan=person["pan"], din=person["din"]))


def _case_product(case: sqlite3.Row) -> ProductConfig:
    """The case's product; a case from before products were recorded is of the default product."""
    try:
        return product_config(case["product"])
    except KeyError:
        return product_config(None)


def _cell(row: dict, name: str) -> str | None:
    value = (row.get(name) or {}).get("value")
    text = str(value).strip() if value is not None else ""
    return text or None


def intake_people(product: ProductConfig, groups: dict) -> list[dict]:
    """The people the intake form names, from its people sections (config/intake.yaml `people`): name,
    role (the section's default role when the row gives none of its roles), PAN and DIN, in the form's
    order. The primary applicant (engine/intake.py primary_row) is marked `primary`."""
    primary = intake.primary_row(product, groups)
    out: list[dict] = []
    for section in intake.people_sections(product):
        for row in groups.get(section["id"]) or []:
            if not _cell(row, "name"):
                continue
            role = _cell(row, "role")
            out.append({
                "name": _cell(row, "name"),
                "role": role if role in section["roles"] else section["default_role"],
                "pan": (_cell(row, "pan") or "").upper() or None,
                "din": _cell(row, "din"),
                "primary": row is primary,
            })
    return out


def _ident(pair) -> str | None:
    if not pair or pair[0] in (None, ""):
        return None
    return str(pair[0]).strip().upper()


def _hint_party(hint: str | None, parties: list[_Party]) -> _Party | None:
    """The one party whose full name appears in the file label, if any."""
    if not hint:
        return None
    hint_tokens = set(tokens(hint))
    found = [
        p
        for p in parties
        if p.role != "borrower" and (name := [t for t in tokens(p.name) if len(t) > 1]) and set(name) <= hint_tokens
    ]
    return found[0] if len(found) == 1 else None


def hint_types(hint: str | None, product: str | None = None) -> set[str]:
    """The document types a file's name suggests (F-10.1): config/app.yaml `label_keywords`, and for a case of a
    product with its own document types, that product's `label_keywords_by_product` as well."""
    if not hint:
        return set()
    app = load_app_config()
    keywords = dict(app.get("label_keywords") or {})
    for type_id, patterns in ((app.get("label_keywords_by_product") or {}).get(product) or {}).items():
        keywords[type_id] = [*keywords.get(type_id, []), *patterns]
    out = set()
    for type_id, patterns in keywords.items():
        if any(re.search(p, hint, re.IGNORECASE) for p in patterns):
            out.add(type_id)
    return out


def case_product(conn: sqlite3.Connection, case_id: str) -> str | None:
    row = conn.execute("SELECT product FROM cases WHERE id = ?", (case_id,)).fetchone()
    return row["product"] if row is not None else None


def refresh(conn: sqlite3.Connection, root: Path, case_id: str) -> list[_Party]:
    tol = name_tolerance(root)
    types_cfg = {t.id: t for t in reader.load_document_types(root).types}
    parties = build_party_set(conn, root, case_id)
    by_id = {p.id: p for p in parties}
    people = [p for p in parties if p.role != "borrower"]
    docs = _active_documents(conn, case_id)

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM parties WHERE case_id = ?", (case_id,))
        for p in parties:
            conn.execute(
                "INSERT INTO parties (id, case_id, name, role, pan, din, source, ord) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (p.id, case_id, p.name, p.role, p.pan, p.din, p.source, p.ord),
            )

        # F-10.1: label hint against the classified types, per file.
        file_types: dict[str, set[str]] = {}
        for doc in docs:
            file_types.setdefault(doc["file_id"], set()).update(_types(doc))
        product = case_product(conn, case_id)
        for doc in docs:
            types = _types(doc)
            expected = hint_types(doc["label_hint"], product)
            mismatch = bool(types) and bool(expected) and not (expected & file_types[doc["file_id"]])
            if "application_message" in types:
                mismatch = False
            conn.execute("UPDATE documents SET label_mismatch = ? WHERE id = ?", (int(mismatch), doc["id"]))

        # F-10.3: attribution of personal documents.
        for doc in docs:
            types = _types(doc)
            if not any(types_cfg.get(t) and types_cfg[t].personal for t in types):
                continue
            party_id, flag, summary, labelled = _attribute(conn, doc, people, tol)
            if flag == "no_party" and _is_lap(conn, case_id):
                party_id, flag = _business_party(conn, root, case_id, doc["id"], party_id, flag)
            if doc["party_override"]:
                party_id = None if doc["party_override"] == "none" else doc["party_override"]
                flag = None
            conn.execute(
                "UPDATE documents SET party_id = ?, party_flag = ? WHERE id = ?", (party_id, flag, doc["id"])
            )
            if party_id in by_id:
                by_id[party_id].kyc.append(doc["id"])
            ref = f"party:{doc['id']}"
            if flag:
                raise_item(
                    conn,
                    case_id=case_id,
                    kind="party",
                    ref=ref,
                    summary=summary,
                    detail={"document_id": doc["id"], "flag": flag, "party_id": party_id, "label_party": labelled},
                )
            else:
                item = conn.execute(
                    "SELECT id FROM review_items WHERE case_id = ? AND kind = 'party' AND ref = ? AND status = 'open'",
                    (case_id, ref),
                ).fetchone()
                if item and not doc["party_override"]:
                    close_item(
                        conn, item_id=item["id"], decision="confirm",
                        reason="The document now matches a party on the case.", decided_by="system",
                    )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return parties


def _is_lap(conn: sqlite3.Connection, case_id: str) -> bool:
    row = conn.execute("SELECT product FROM cases WHERE id = ?", (case_id,)).fetchone()
    return bool(row) and row["product"] == LAP_PRODUCT


def _business_party(conn: sqlite3.Connection, root: Path, case_id: str, doc_id: str,
                    party_id: str | None, flag: str | None) -> tuple[str | None, str | None]:
    """A loan against property document that names no applicant may still be an applicant's business's
    (its GSTIN, Udyam number or trade name): it is flagged only when the checklist does not attribute it either."""
    from . import cases
    from .lap.checklist import attributed_applicants

    key = attributed_applicants(conn, root, cases.get_case(conn, case_id)).get(doc_id)
    return (stable_id("PTY", case_id, key), None) if key else (party_id, flag)


def _document_aadhaar(identity: dict, fields: dict, people: list[_Party]) -> str | None:
    """The last four digits of the Aadhaar number a document carries, read only when a party has them
    (so a business-banking case, whose parties have none, never reads it)."""
    if not any(p.aadhaar_last4 for p in people):
        return None
    from .lap.parties import AADHAAR_FIELDS, last4

    found = identity.get("aadhaar") or next((fields[f][0] for f in AADHAAR_FIELDS if f in fields), None)
    return last4(found)


def _attribute(
    conn: sqlite3.Connection, doc: sqlite3.Row, people: list[_Party], tol: float
) -> tuple[str | None, str | None, str, str | None]:
    identity = json.loads(doc["identity"] or "{}")
    fields = field_map(conn, doc["id"])
    name = identity.get("name") or (fields.get("person_name") or (None, None))[0]
    pan = (identity.get("pan") or (fields.get("pan") or (None, None))[0] or "").strip().upper() or None
    din = (identity.get("din") or "").strip() or None
    label = doc["archive_path"] or doc["original_name"]
    aadhaar = _document_aadhaar(identity, fields, people)

    match = None
    if pan:
        match = next((p for p in people if p.pan and p.pan == pan), None)
    if match is None and din:
        match = next((p for p in people if p.din and p.din == din), None)
    if match is None and aadhaar:
        match = next((p for p in people if p.aadhaar_last4 == aadhaar), None)
    if match is None and name:
        scored = sorted(((similarity(name, p.name), p.ord, p) for p in people), key=lambda s: (-s[0], s[1]))
        if scored and scored[0][0] >= tol:
            match = scored[0][2]
        else:
            # A party known only as a list printed it ("Mr. A B C, Managing Director"): the one whose name holds this.
            holding = [p for p in people if _contains(p.name, name)]
            match = holding[0] if len(holding) == 1 else None
    labelled = _hint_party(doc["label_hint"], people)
    if match is not None and name and (pan or din or aadhaar) and similarity(name, match.name) < tol:
        # An identifier names one party and the printed name another: the document is internally
        # inconsistent. The identifier's party is proposed; a person decides.
        named = max(people, key=lambda p: (similarity(name, p.name), -p.ord))
        if named.id != match.id and similarity(name, named.name) >= tol:
            how = ("PAN" if pan and match.pan == pan
                   else "Aadhaar" if aadhaar and match.aadhaar_last4 == aadhaar else "DIN")
            return (
                match.id,
                "conflict",
                f"{label}: {how} matches {match.name} but the name printed is {named.name}; proposed under {match.name}",
                named.name,
            )
    if match is None:
        who = name or "an unnamed person"
        return None, "no_party", f"{label}: {who} matches no party on this case; may not belong to this case", None
    if labelled is not None and labelled.id != match.id:
        how = ("PAN" if pan and match.pan == pan else "DIN" if din and match.din == din
               else "Aadhaar" if aadhaar and match.aadhaar_last4 == aadhaar else "name")
        return (
            match.id,
            "refiled",
            f"{label}: labelled {labelled.name}, {how} matches {match.name}; filed under {match.name}",
            labelled.name,
        )
    return match.id, None, "", None


def list_parties(conn: sqlite3.Connection, case_id: str) -> list[Party]:
    kyc: dict[str, list[str]] = {}
    for row in conn.execute(
        """SELECT id, party_id FROM documents WHERE case_id = ? AND party_id IS NOT NULL
           AND status NOT IN ('duplicate', 'superseded') ORDER BY created_at, id""",
        (case_id,),
    ):
        kyc.setdefault(row["party_id"], []).append(row["id"])
    return [
        Party(
            id=row["id"],
            case_id=case_id,
            name=row["name"],
            role=row["role"],
            pan=row["pan"],
            din=row["din"],
            source=row["source"],
            kyc_document_ids=kyc.get(row["id"], []),
        )
        for row in conn.execute("SELECT * FROM parties WHERE case_id = ? ORDER BY ord", (case_id,))
    ]

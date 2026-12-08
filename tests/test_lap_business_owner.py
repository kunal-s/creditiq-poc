"""Loan against property: a self-employed applicant's business documents (the current-account statement,
the financial statements, the Udyam certificate) carry the trade name, not the person's. They are
attributed to the applicant whose business it is (engine/lap/business.py, engine/lap/checklist.py
`owners_for`), not left to wait as naming someone else. Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, db
from engine.lap.checklist import attributed_applicants
from engine.util import stable_id
from tests.conftest import set_as_of
from tests.test_lap_checklist import applicant, body, checklist, create, items
from tests.triangulation import add_doc

PAN_A, GSTIN_A, UDYAM_A = "ABCDE1234F", "27ABCDE1234F1Z5", "UDYAM-MH-18-0012345"
PAN_B, GSTIN_B = "PQRST6789K", "27PQRST6789K1ZB"
TRADE = "Joshi Hardware and Electricals"
ITEM = "lap_business_bank_statements"
WAITING = "1 document not yet attributed to an applicant"


def _case(client: TestClient, root: Path, *rows: dict) -> tuple[dict, str]:
    return create(client, body(list(rows)), root)


def _two_businesses(client: TestClient, root: Path) -> tuple[dict, str]:
    return _case(client, root,
                 applicant("Meera Joshi", "senp", pan=PAN_A, gstin=GSTIN_A, udyam=UDYAM_A),
                 applicant("Anil Joshi", "senp", "co_applicant", pan=PAN_B, gstin=GSTIN_B))


def _statement(root: Path, case_id: str, name: str, fields: dict | None = None) -> str:
    doc = add_doc(root, case_id, "bank_statement", fields or {})
    conn = db.connect(root)
    try:
        conn.execute("UPDATE documents SET identity = ? WHERE id = ?", (json.dumps({"name": name}), doc))
        conn.commit()
    finally:
        conn.close()
    return doc


def _status(client: TestClient, headers: dict, case_id: str) -> dict[str, tuple[str, list[str]]]:
    found = items(checklist(client, headers, case_id))
    return {k: (found[k]["status"], found[k]["document_ids"]) for k in (f"{ITEM}:a1", f"{ITEM}:a2") if k in found}


def test_a_document_with_an_applicants_gstin_counts_for_that_applicant(client: TestClient, published_data_root: Path):
    headers, case_id = _two_businesses(client, published_data_root)
    doc = _statement(published_data_root, case_id, "JOSHI TRADING CO", {"gstin": GSTIN_B})
    got = _status(client, headers, case_id)
    assert got[f"{ITEM}:a2"][1] == [doc] and got[f"{ITEM}:a2"][0] != "in_review"
    assert got[f"{ITEM}:a1"] == ("missing", [])


def test_a_document_with_an_applicants_udyam_number_counts_for_that_applicant(client: TestClient,
                                                                              published_data_root: Path):
    headers, case_id = _two_businesses(client, published_data_root)
    doc = _statement(published_data_root, case_id, "JOSHI TRADING CO", {"udyam_number": "udyam mh 18 0012345"})
    got = _status(client, headers, case_id)
    assert got[f"{ITEM}:a1"][1] == [doc] and got[f"{ITEM}:a2"] == ("missing", [])


def test_a_pan_inside_an_applicants_gstin_counts_for_that_applicant(client: TestClient, published_data_root: Path):
    headers, case_id = _case(client, published_data_root,
                             applicant("Meera Joshi", "senp", gstin=GSTIN_A),
                             applicant("Anil Joshi", "senp", "co_applicant", gstin=GSTIN_B))
    doc = _statement(published_data_root, case_id, "JOSHI TRADING CO", {"pan": PAN_A})
    got = _status(client, headers, case_id)
    assert got[f"{ITEM}:a1"][1] == [doc] and got[f"{ITEM}:a2"] == ("missing", [])


def test_a_trade_name_known_from_the_applicants_own_documents_counts_for_that_applicant(client: TestClient,
                                                                                         published_data_root: Path):
    headers, case_id = _two_businesses(client, published_data_root)
    add_doc(published_data_root, case_id, "gstr_3b", {"gstin": GSTIN_A, "legal_name": "MEERA JOSHI",
                                                        "trade_name": TRADE.upper()})
    doc = _statement(published_data_root, case_id, f"M/s {TRADE}")
    got = _status(client, headers, case_id)
    assert got[f"{ITEM}:a1"][1] == [doc] and got[f"{ITEM}:a2"] == ("missing", [])


def test_an_organisations_name_counts_for_the_single_applicant_whose_items_take_it(client: TestClient,
                                                                                  published_data_root: Path):
    headers, case_id = _case(client, published_data_root, applicant("Meera Joshi", "senp", pan=PAN_A),
                             applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B))
    doc = _statement(published_data_root, case_id, "JOSHI HARDWARE AND ELECTRICALS Your Base Branch")
    assert _status(client, headers, case_id)[f"{ITEM}:a1"][1] == [doc]


def test_an_organisations_name_still_waits_when_two_applicants_could_take_it(client: TestClient,
                                                                            published_data_root: Path):
    headers, case_id = _two_businesses(client, published_data_root)
    doc = _statement(published_data_root, case_id, "JOSHI HARDWARE AND ELECTRICALS")
    for item_id, (status, ids) in _status(client, headers, case_id).items():
        assert (status, ids) == ("in_review", [doc]), item_id
    found = items(checklist(client, headers, case_id))
    assert found[f"{ITEM}:a1"]["deficiency"] == WAITING


def test_a_person_who_is_not_an_applicant_is_still_someone_else(client: TestClient, published_data_root: Path):
    headers, case_id = _case(client, published_data_root, applicant("Meera Joshi", "senp", pan=PAN_A))
    doc = _statement(published_data_root, case_id, "Someone Else")
    status, ids = _status_one(client, headers, case_id)
    assert (status, ids) == ("in_review", [doc])


def test_an_organisation_with_a_gstin_that_is_no_applicants_is_someone_elses(client: TestClient,
                                                                            published_data_root: Path):
    headers, case_id = _case(client, published_data_root, applicant("Meera Joshi", "senp", pan=PAN_A, gstin=GSTIN_A))
    doc = _statement(published_data_root, case_id, "OTHER TRADERS", {"gstin": GSTIN_B})
    assert _status_one(client, headers, case_id) == ("in_review", [doc])


def _status_one(client: TestClient, headers: dict, case_id: str) -> tuple[str, list[str]]:
    item = items(checklist(client, headers, case_id))[f"{ITEM}:a1"]
    return item["status"], item["document_ids"]


def test_a_persons_own_decision_comes_before_the_business_rules(client: TestClient, published_data_root: Path):
    headers, case_id = _two_businesses(client, published_data_root)
    doc = _statement(published_data_root, case_id, "JOSHI TRADING CO", {"gstin": GSTIN_A})
    conn = db.connect(published_data_root)
    try:
        conn.execute("UPDATE documents SET party_override = ? WHERE id = ?", (stable_id("PTY", case_id, "a2"), doc))
        conn.commit()
    finally:
        conn.close()
    got = _status(client, headers, case_id)
    assert got[f"{ITEM}:a2"][1] == [doc] and got[f"{ITEM}:a1"] == ("missing", [])


def test_the_party_flags_follow_the_checklists_attribution(client: TestClient, published_data_root: Path):
    _, case_id = _two_businesses(client, published_data_root)
    doc = _statement(published_data_root, case_id, "JOSHI TRADING CO", {"gstin": GSTIN_B})
    stray = _statement(published_data_root, case_id, "Someone Else")
    set_as_of(published_data_root, case_id, "2026-09-29")
    conn = db.connect(published_data_root)
    try:
        found = attributed_applicants(conn, published_data_root, cases.get_case(conn, case_id))
    finally:
        conn.close()
    assert found[doc] == "a2" and stray not in found


# --- A rent agreement names its landlord and its tenant, not one person (config/app.yaml `lap_business.party_fields`) ---

PAN_CO = "AAACK4321M"
COMPANY = "Kesar Fabricators Private Limited"


def _company_and_director(client: TestClient, root: Path) -> tuple[dict, str]:
    return _case(client, root,
                 applicant(COMPANY, "non_individual", constitution="private_limited", pan=PAN_CO, other_income=["rental"]),
                 applicant("Suresh Kumar Patil", "salaried", "co_applicant", pan=PAN_B, aadhaar_last4="3317"))


def _attributed(root: Path, case_id: str) -> dict[str, str]:
    set_as_of(root, case_id, "2026-09-29")
    conn = db.connect(root)
    try:
        return attributed_applicants(conn, root, cases.get_case(conn, case_id))
    finally:
        conn.close()


def test_a_rent_agreement_counts_for_the_applicant_who_lets_the_property(client: TestClient,
                                                                         published_data_root: Path):
    headers, case_id = _company_and_director(client, published_data_root)
    doc = add_doc(published_data_root, case_id, "rent_agreement", {
        "landlord_name": COMPANY, "tenant_name": "Lakeshore Analytics Services LLP", "monthly_rent": 85000})
    assert _attributed(published_data_root, case_id)[doc] == "a1"
    found = items(checklist(client, headers, case_id))
    assert found["lap_rent_agreement:a1"]["status"] != "in_review"
    assert found["lap_rent_agreement:a1"]["document_ids"] == [doc]


def test_a_rent_agreement_counts_for_the_applicant_who_is_its_tenant(client: TestClient, published_data_root: Path):
    _, case_id = _company_and_director(client, published_data_root)
    doc = add_doc(published_data_root, case_id, "rent_agreement", {
        "landlord_name": "Ramesh Govind Kale", "tenant_name": "Suresh Kumar Patil"})
    assert _attributed(published_data_root, case_id)[doc] == "a2"


def test_a_rent_agreement_between_two_people_not_on_the_application_counts_for_no_one(client: TestClient,
                                                                                    published_data_root: Path):
    headers, case_id = _company_and_director(client, published_data_root)
    doc = add_doc(published_data_root, case_id, "rent_agreement", {
        "landlord_name": "Ramesh Govind Kale", "tenant_name": "Lata Ramesh Kale"})
    assert doc not in _attributed(published_data_root, case_id)
    found = items(checklist(client, headers, case_id))
    assert (found["lap_rent_agreement:a1"]["status"], found["lap_rent_agreement:a1"]["document_ids"]) == ("in_review", [doc])

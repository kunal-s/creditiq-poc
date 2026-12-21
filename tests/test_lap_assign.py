"""Loan against property: a person marks a file as one of the LAP-only document types, by hand
(docs/lap-functional-requirements.md L-07; test plan TC-L14; plan §6 Phase 2).

The service that reads documents recognises only published types, so a document marked as a pending type is
not read again: the person's word is its type, and the LAP checklist counts it. Business banking offers what
it offered before. Documents are filed straight into the store; every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from engine import db
from engine.configstore import reader
from engine.review_items import raise_item
from tests import lap_support
from tests.conftest import ANALYST, RM, make_case, new_case, set_as_of, sign_in

PAN = "ABCDE1234F"
AS_OF = "2026-09-29"


def create_lap_case(client: TestClient, root: Path) -> tuple[dict, str]:
    headers = sign_in(client, RM)
    body = {
        "loan": lap_support.loan({"case_type": "fresh", "loan_amount_inr": 8_500_000}),
        "applicants": [{"key": "a1", "values": {"name": "Meera Joshi", "profile": "senp", "pan": PAN}}],
        "properties": [{"key": "p1", "values": lap_support.prop({"city": "Pune", "property_type": "residential_flat"})}],
    }
    response = client.post("/api/lap/cases", json=body, headers=headers)
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    set_as_of(root, case_id, AS_OF)
    return headers, case_id


def file_unclassified(root: Path, case_id: str, name: str = "scan_0001.pdf") -> tuple[str, str]:
    """An unclassified document and the review item a person decides it by: (document id, item id)."""
    conn = db.connect(root)
    try:
        file_id, doc_id = f"F-{name}", f"D-{name}"
        conn.execute(
            """INSERT INTO files (id, case_id, sha256, original_name, content_type, size_bytes, channel, uploaded_by,
               uploaded_at, status, processed_at) VALUES (?, ?, ?, ?, 'application/pdf', 1, 'upload', 'test',
               '2026-09-29T00:00:00Z', 'registered', '2026-09-29T00:00:00Z')""",
            (file_id, case_id, file_id, name))
        conn.execute(
            """INSERT INTO documents (id, case_id, file_id, page_from, page_to, pages, grade, classification, status,
               created_at) VALUES (?, ?, ?, 1, 1, '[]', 'A', ?, 'unclassified', '2026-09-29T00:00:00Z')""",
            (doc_id, case_id, file_id, json.dumps({"types": [], "confidence": 0.0, "exit_tier": "signals",
                                                   "signals": [], "candidates": []})))
        item = raise_item(conn, case_id=case_id, kind="type", ref=f"document:{doc_id}",
                          summary=f"{name} p1: type not recognised", detail={"document_id": doc_id, "candidates": []})
        conn.commit()
        return doc_id, item
    finally:
        conn.close()


def decide(client: TestClient, headers: dict, item_id: str, value: str):
    return client.post(f"/api/review/{item_id}/decision", headers=headers,
                       json={"decision": "assign", "value": value, "reason": "Marked by hand"})


def rows(root: Path, sql: str, *args) -> list:
    conn = db.connect(root)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def reads(root: Path, case_id: str) -> int:
    """The jobs that send the case's pages to the service to be read again: a document read again (`reextract`), or a
    change of type with something to read (`retype_document`, engine/corrections.py)."""
    jobs = rows(root, "SELECT kind, payload FROM jobs WHERE case_id = ? AND kind IN ('reextract', 'retype_document')",
                case_id)
    return sum(1 for j in jobs if j["kind"] == "reextract"
               or json.loads(j["payload"]).get("reread") or json.loads(j["payload"]).get("add"))


def checklist(client: TestClient, headers: dict, case_id: str) -> dict:
    response = client.get(f"/api/cases/{case_id}/checklist", headers=headers)
    assert response.status_code == 200, response.text
    return {i["item_id"]: i for i in response.json()["items"]}


def test_the_lap_only_types_are_offered_to_assign_and_none_of_them_is_published(client: TestClient,
                                                                                 published_data_root: Path):
    headers = sign_in(client, RM)
    offered = client.get("/api/lap/document-types", headers=headers)
    assert offered.status_code == 200, offered.text
    ids = [t["id"] for t in offered.json()]
    taxonomy = reader.load_checklist_taxonomy(published_data_root).lap
    assert ids == [p.id for p in taxonomy.pending_document_types]
    # A salary slip is a published type (config/document_types.yaml): read like any other, not assigned here.
    assert "sale_deed" in ids and "salary_slip" not in ids
    published = {t.id for t in reader.load_document_types(published_data_root).types}
    assert not published & set(ids)
    assert client.get("/api/lap/document-types").status_code == 401


def test_a_file_marked_as_a_sale_deed_counts_for_the_title_deed_item(client: TestClient, published_data_root: Path):
    headers, case_id = create_lap_case(client, published_data_root)
    analyst = sign_in(client, ANALYST)
    assert checklist(client, headers, case_id)["lap_title_deed:p1"]["status"] != "satisfied"
    doc_id, item_id = file_unclassified(published_data_root, case_id)

    response = decide(client, analyst, item_id, "sale_deed")
    assert response.status_code == 200, response.text

    [doc] = rows(published_data_root, "SELECT assigned_types, status FROM documents WHERE id = ?", doc_id)
    assert json.loads(doc["assigned_types"]) == ["sale_deed"] and doc["status"] == "classified"
    found = checklist(client, headers, case_id)["lap_title_deed:p1"]
    assert found["status"] == "satisfied" and found["document_ids"] == [doc_id]


def test_a_type_marked_by_hand_is_not_sent_to_the_service_to_be_read_again(client: TestClient,
                                                                           published_data_root: Path):
    headers, case_id = create_lap_case(client, published_data_root)
    doc_id, item_id = file_unclassified(published_data_root, case_id)
    assert decide(client, sign_in(client, ANALYST), item_id, "sale_deed").status_code == 200
    assert reads(published_data_root, case_id) == 0
    [entry] = rows(published_data_root,
                   "SELECT detail FROM decision_log WHERE action = 'review.decided' AND case_id = ?", case_id)
    assert json.loads(entry["detail"])["assigned_type"] == "sale_deed"


def test_a_published_type_is_still_read_again_on_a_lap_case(client: TestClient, published_data_root: Path):
    headers, case_id = create_lap_case(client, published_data_root)
    doc_id, item_id = file_unclassified(published_data_root, case_id)
    assert decide(client, sign_in(client, ANALYST), item_id, "company_pan").status_code == 200
    assert reads(published_data_root, case_id) == 1


def test_a_type_that_is_in_no_list_is_refused_on_a_lap_case(client: TestClient, published_data_root: Path):
    headers, case_id = create_lap_case(client, published_data_root)
    _, item_id = file_unclassified(published_data_root, case_id)
    assert decide(client, sign_in(client, ANALYST), item_id, "moon_deed").status_code == 422


def test_a_business_banking_case_offers_what_it_offered_before(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    case_id = make_case(client, rm, published_data_root, borrower="Heronbay Polymers Pvt Ltd",
                        facilities=["cash_credit"], amount_inr=30_000_000, collateral_present=False)
    doc_id, item_id = file_unclassified(published_data_root, case_id)
    refused = decide(client, sign_in(client, ANALYST), item_id, "sale_deed")
    assert refused.status_code == 422 and "closed list" in refused.json()["detail"]
    assert rows(published_data_root, "SELECT assigned_types FROM documents WHERE id = ?", doc_id)[0][0] is None
    assert decide(client, sign_in(client, ANALYST), item_id, "company_pan").status_code == 200


def test_a_case_created_from_the_business_form_has_no_lap_only_types_to_assign(client: TestClient,
                                                                               published_data_root: Path):
    from engine import cases
    from engine.lap import document_types

    rm = sign_in(client, RM)
    bbg = client.post("/api/cases", json=new_case(), headers=rm).json()["id"]
    conn = db.connect(published_data_root)
    try:
        assert document_types.assignable_ids(conn, published_data_root, bbg) == set()
        assert cases.get_case(conn, bbg).product != "lap"
    finally:
        conn.close()

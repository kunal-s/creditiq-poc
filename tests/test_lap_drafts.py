"""Loan against property: a form saved as a draft before the case exists (docs/lap-functional-requirements.md
L-02.4). A draft has no case ID and no checklist, belongs to the person who saved it, and never touches the case
numbers. Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from engine import db
from tests import lap_support
from tests.conftest import ANALYST, RM, sign_in

PAN = "ABCDE1234F"


def draft_body(**extra) -> dict:
    return {
        "loan": {"case_type": "fresh", "loan_amount_inr": 8_500_000},
        "applicants": [{"key": "a1", "values": {"name": "Meera Joshi", "pan": PAN, "role": "applicant"}}],
        "properties": [{"key": "p1", "values": {"city": "Pune"}}],
        "message_fields": ["loan.loan_amount_inr", "applicants[0].name"],
        **extra,
    }


def rows(root: Path, sql: str, *args) -> list:
    conn = db.connect(root)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def test_a_draft_is_saved_listed_reopened_replaced_and_deleted(client: TestClient):
    headers = sign_in(client, RM)
    saved = client.post("/api/lap/drafts", json=draft_body(), headers=headers)
    assert saved.status_code == 201, saved.text
    draft = saved.json()
    assert draft["id"].startswith("DRAFT-") and draft["title"] == "Meera Joshi"
    assert draft["message_fields"] == ["loan.loan_amount_inr", "applicants[0].name"]

    listed = client.get("/api/lap/drafts", headers=headers).json()
    assert [(d["id"], d["title"], d["amount_inr"]) for d in listed] == [(draft["id"], "Meera Joshi", 8_500_000)]

    assert client.get(f"/api/lap/drafts/{draft['id']}", headers=headers).json() == draft

    changed = draft_body(title="Kestrel LAP", loan={"case_type": "top_up", "loan_amount_inr": 9_000_000})
    replaced = client.put(f"/api/lap/drafts/{draft['id']}", json=changed, headers=headers)
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["id"] == draft["id"] and replaced.json()["title"] == "Kestrel LAP"
    assert replaced.json()["created_at"] == draft["created_at"]
    assert client.get("/api/lap/drafts", headers=headers).json()[0]["amount_inr"] == 9_000_000

    assert client.delete(f"/api/lap/drafts/{draft['id']}", headers=headers).status_code == 204
    assert client.get("/api/lap/drafts", headers=headers).json() == []
    assert client.get(f"/api/lap/drafts/{draft['id']}", headers=headers).status_code == 404


def test_a_draft_has_no_case_id_and_no_checklist_and_uses_no_case_number(client: TestClient, published_data_root: Path):
    headers = sign_in(client, RM)
    client.post("/api/lap/drafts", json=draft_body(), headers=headers)
    assert client.get("/api/cases", headers=headers).json() == []
    for table in ("cases", "lap_cases", "lap_applicants", "lap_properties", "files"):
        assert rows(published_data_root, f'SELECT COUNT(*) FROM "{table}"')[0][0] == 0, table
    stored = json.loads(rows(published_data_root, "SELECT form FROM lap_drafts")[0]["form"])
    assert set(stored) == {"loan", "applicants", "properties", "message_fields"}  # no files, no case

    created = client.post("/api/lap/cases", json={
        "loan": lap_support.loan({"case_type": "fresh", "loan_amount_inr": 8_500_000}),
        "applicants": [{"key": "a1", "values": lap_support.applicant({"name": "Meera Joshi", "profile": "senp"})}],
        "properties": [{"key": "p1", "values": lap_support.prop({"city": "Pune"})}]}, headers=headers)
    assert created.status_code == 201 and created.json()["id"].endswith("000001")


def test_a_draft_keeps_what_is_typed_even_when_it_is_not_valid_yet(client: TestClient):
    headers = sign_in(client, RM)
    body = draft_body()
    body["applicants"][0]["values"]["pan"] = "ABCDE12"  # half typed
    body["loan"] = {}
    assert client.post("/api/lap/drafts", json=body, headers=headers).status_code == 201


def test_a_draft_is_its_owners_alone(client: TestClient):
    mine, other = sign_in(client, RM), sign_in(client, ANALYST)
    draft = client.post("/api/lap/drafts", json=draft_body(), headers=mine).json()
    assert client.get("/api/lap/drafts", headers=other).json() == []
    for call in (lambda: client.get(f"/api/lap/drafts/{draft['id']}", headers=other),
                 lambda: client.put(f"/api/lap/drafts/{draft['id']}", json=draft_body(), headers=other),
                 lambda: client.delete(f"/api/lap/drafts/{draft['id']}", headers=other)):
        assert call().status_code in (403, 404)
    assert client.get(f"/api/lap/drafts/{draft['id']}", headers=mine).status_code == 200


def test_a_draft_needs_a_session(client: TestClient):
    assert client.get("/api/lap/drafts").status_code == 401
    assert client.post("/api/lap/drafts", json=draft_body()).status_code == 401


def test_a_draft_refuses_what_the_store_must_not_keep(client: TestClient):
    headers = sign_in(client, RM)

    def refused(change) -> str:
        body = draft_body()
        change(body)
        response = client.post("/api/lap/drafts", json=body, headers=headers)
        assert response.status_code == 422, response.text
        return response.json()["detail"]

    assert "not a field" in refused(lambda b: b["loan"].update(favourite_colour="blue"))
    assert "last four digits" in refused(lambda b: b["applicants"][0]["values"].update(aadhaar_last4="123456789012"))
    assert "longer than" in refused(lambda b: b["loan"].update(existing_lender="x" * 201))
    assert "at most" in refused(lambda b: b.update(properties=[{"key": f"p{n}", "values": {}} for n in range(4)]))
    assert "used twice" in refused(lambda b: b["applicants"].append({"key": "a1", "values": {}}))
    assert "form paths" in refused(lambda b: b.update(message_fields=["x" * 200]))
    assert "too large" in refused(lambda b: b["applicants"][0]["values"].update(other_income=["rental"] * 20_000))


def test_the_log_names_the_draft_and_nothing_of_the_form(client: TestClient, published_data_root: Path):
    headers = sign_in(client, RM)
    draft = client.post("/api/lap/drafts", json=draft_body(), headers=headers).json()
    client.delete(f"/api/lap/drafts/{draft['id']}", headers=headers)
    entries = rows(published_data_root, "SELECT action, case_id, detail FROM decision_log WHERE action LIKE 'lap.draft.%'")
    assert [(e["action"], e["case_id"]) for e in entries] == [("lap.draft.saved", None), ("lap.draft.deleted", None)]
    assert all(json.loads(e["detail"]) == {"draft_id": draft["id"]} for e in entries)
    assert PAN not in json.dumps([dict(e) for e in entries])

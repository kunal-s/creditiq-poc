"""Loan against property: changes to a case after it was created (docs/lap-functional-requirements.md
L-03.7, L-06.7; test plan TC-L22): the same checks as creation, stable keys, a reason and a decision-log
record for each change, and a checklist that follows. Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from engine import db
from tests import lap_support
from tests.conftest import ANALYST, MANAGER, RM, sign_in
from tests.test_lap_checklist import PAN_A, PAN_B, absent, applicant, body, checklist, create, items
from tests.triangulation import add_doc

REASON = "Customer asked for the change"


def _two(client: TestClient, root: Path | None = None, **kw) -> tuple[dict, str]:
    payload = body([applicant("Meera Joshi", "senp", pan=PAN_A),
                    applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B)],
                   [{"city": "Pune", "pin": "411038", "owners": ["a1", "a2"]}], **kw)
    return create(client, payload, root)


def _put(client, headers, path, payload):
    return client.put(path, json=payload, headers=headers)


def _log(root: Path, case_id: str, action: str) -> list[dict]:
    conn = db.connect(root)
    try:
        rows = conn.execute("SELECT * FROM decision_log WHERE case_id = ? AND action = ? ORDER BY rowid",
                            (case_id, action)).fetchall()
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
    finally:
        conn.close()


def _root(client) -> Path:
    import os
    return Path(os.environ["CREDITIQ_DATA_ROOT"])


def test_changing_a_profile_rederives_the_checklist_and_moves_items_to_not_applicable(client: TestClient):
    headers, case_id = _two(client)
    assert "lap_salary_slips:a2" in items(checklist(client, headers, case_id))
    new = {"name": "Anil Joshi", "role": "co_applicant", "profile": "senp", "pan": PAN_B}
    response = _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a2", {"values": new, "reason": REASON})
    assert response.status_code == 200, response.text
    assert response.json()["applicants"][1]["profile"] == "senp"
    r = checklist(client, headers, case_id)
    assert "lap_salary_slips:a2" not in items(r)
    assert absent(r)["lap_salary_slips:a2"]["reason"] == "Anil Joshi is self-employed non-professional"
    assert "lap_itr:a2" in items(r)


def test_other_income_and_role_can_change(client: TestClient):
    headers, case_id = _two(client)
    new = lap_support.applicant({"name": "Anil Joshi", "role": "guarantor", "profile": "salaried", "other_income": ["rental"]})
    response = _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a2", {"values": new, "reason": REASON})
    assert response.status_code == 200, response.text
    a2 = response.json()["applicants"][1]
    assert (a2["role_label"], a2["values"]["other_income"]) == ("Guarantor", ["rental"])


def test_a_change_is_checked_as_creation_checks_it_and_leaves_the_case_as_it_was(client: TestClient):
    headers, case_id = _two(client)
    bad = {"name": "Anil Joshi", "role": "applicant", "profile": "salaried", "pan": "NOT-A-PAN"}
    response = _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a2", {"values": bad, "reason": REASON})
    assert response.status_code == 422
    fields = {i["field"] for i in response.json()["detail"]["invalid"]}
    assert fields == {"values.pan", "values.role"}
    kept = client.get(f"/api/lap/cases/{case_id}", headers=headers).json()
    assert kept["applicants"][1]["role"] == "co_applicant" and kept["applicants"][1]["values"]["pan"] == PAN_B
    assert _log(_root(client), case_id, "lap.applicant.changed") == []


def test_a_reason_is_required(client: TestClient):
    headers, case_id = _two(client)
    new = lap_support.applicant({"name": "Anil Joshi", "role": "co_applicant", "profile": "salaried"})
    for reason in ("", "   "):
        response = _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a2", {"values": new, "reason": reason})
        assert response.status_code == 422


def test_each_change_is_in_the_decision_log_with_who_when_why_and_before_after_pan_masked(client: TestClient):
    headers, case_id = _two(client)
    new = {"name": "Anil Joshi", "role": "co_applicant", "profile": "sep", "pan": "PQRST6789L"}
    assert _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a2",
                {"values": new, "reason": REASON}).status_code == 200
    (entry,) = _log(_root(client), case_id, "lap.applicant.changed")
    assert entry["actor"] == "arjun-deshpande" and entry["at"]
    detail = entry["detail"]
    assert detail["reason"] == REASON and detail["key"] == "a2"
    assert detail["changed"]["profile"] == {"before": "salaried", "after": "sep"}
    assert detail["changed"]["pan"] == {"before": "PQ******9K", "after": "PQ******9L"}
    assert PAN_B not in json.dumps(entry["detail"])


def test_adding_a_co_applicant_takes_the_next_key_and_a_removed_key_is_never_reused(client: TestClient):
    headers, case_id = _two(client)
    row = lap_support.applicant({"name": "Ravi Joshi", "role": "guarantor", "profile": "salaried"})
    added = client.post(f"/api/lap/cases/{case_id}/applicants", json={"values": row, "reason": REASON},
                        headers=headers)
    assert added.status_code == 201, added.text
    assert [a["key"] for a in added.json()["applicants"]] == ["a1", "a2", "a3"]
    removed = client.post(f"/api/lap/cases/{case_id}/applicants/a3/removal", json={"reason": REASON}, headers=headers)
    assert removed.status_code == 200, removed.text
    again = client.post(f"/api/lap/cases/{case_id}/applicants", json={"values": row, "reason": REASON},
                        headers=headers)
    assert [a["key"] for a in again.json()["applicants"]] == ["a1", "a2", "a4"]
    assert [e["detail"]["key"] for e in _log(_root(client), case_id, "lap.applicant.added")] == ["a3", "a4"]


def test_a_second_main_applicant_cannot_be_added(client: TestClient):
    headers, case_id = _two(client)
    row = {"name": "Ravi Joshi", "role": "applicant", "profile": "salaried"}
    response = client.post(f"/api/lap/cases/{case_id}/applicants", json={"values": row, "reason": REASON},
                           headers=headers)
    assert response.status_code == 422
    assert "values.role" in {i["field"] for i in response.json()["detail"]["invalid"]}


def test_removing_a_co_applicant_keeps_the_others_keys_and_takes_the_owner_off_the_property(client: TestClient):
    headers, case_id = _two(client)
    response = client.post(f"/api/lap/cases/{case_id}/applicants/a2/removal", json={"reason": REASON}, headers=headers)
    assert response.status_code == 200, response.text
    out = response.json()
    assert [a["key"] for a in out["applicants"]] == ["a1"]
    assert out["properties"][0]["values"]["owners"] == ["a1"]
    r = checklist(client, headers, case_id)
    assert not [i for i in items(r) if i.endswith(":a2")]
    (entry,) = _log(_root(client), case_id, "lap.applicant.removed")
    assert entry["detail"]["key"] == "a2" and entry["detail"]["owner_of"] == ["p1"]


def test_the_main_applicant_cannot_be_removed_and_an_unknown_one_is_not_found(client: TestClient):
    headers, case_id = _two(client)
    assert client.post(f"/api/lap/cases/{case_id}/applicants/a1/removal", json={"reason": REASON},
                       headers=headers).status_code == 409
    assert client.post(f"/api/lap/cases/{case_id}/applicants/a9/removal", json={"reason": REASON},
                       headers=headers).status_code == 404


def test_documents_of_a_removed_applicant_stay_and_wait_for_a_person(client: TestClient, published_data_root: Path):
    pan_c = "LMNOP4321Q"
    payload = body([applicant("Meera Joshi", "salaried", pan=PAN_A),
                    applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B),
                    applicant("Ravi Joshi", "salaried", "guarantor", pan=pan_c)])
    headers, case_id = create(client, payload, published_data_root)
    doc = add_doc(published_data_root, case_id, "form_16", {"pan": pan_c})
    assert items(checklist(client, headers, case_id))["lap_form_16:a3"]["status"] == "satisfied"
    removed = client.post(f"/api/lap/cases/{case_id}/applicants/a3/removal", json={"reason": REASON}, headers=headers)
    assert removed.status_code == 200, removed.text
    conn = db.connect(published_data_root)
    try:
        assert conn.execute("SELECT status FROM documents WHERE id = ?", (doc,)).fetchone()["status"] == "accepted"
    finally:
        conn.close()
    r = checklist(client, headers, case_id)
    assert not [i for i in items(r) if i.endswith(":a3")]
    for key in ("a1", "a2"):
        waiting = items(r)[f"lap_form_16:{key}"]
        assert waiting["status"] == "in_review" and waiting["document_ids"] == [doc]
        assert waiting["deficiency"].startswith("1 document not yet attributed to an applicant")


def test_a_property_and_its_owners_can_change(client: TestClient):
    headers, case_id = _two(client)
    new = {"city": "Mumbai", "pin": "400001", "property_type": "commercial_shop", "owners": ["a2"],
           "other_owners": ["Ramesh Kulkarni"]}
    response = _put(client, headers, f"/api/lap/cases/{case_id}/properties/p1", {"values": new, "reason": REASON})
    assert response.status_code == 200, response.text
    assert response.json()["properties"][0]["values"]["owners"] == ["a2"]
    r = checklist(client, headers, case_id)
    assert r["groups"][2] == "Property 1 · Mumbai 400001"
    assert "lap_owner_to_join:p1:ramesh-kulkarni" in items(r)
    assert absent(r)["lap_society_noc:p1"]["reason"] == "Property 1 is recorded as commercial shop"


def test_an_owner_who_is_not_on_the_case_is_refused_as_at_creation(client: TestClient):
    headers, case_id = _two(client)
    new = {"city": "Pune", "owners": ["a7"]}
    response = _put(client, headers, f"/api/lap/cases/{case_id}/properties/p1", {"values": new, "reason": REASON})
    assert response.status_code == 422
    assert [i["field"] for i in response.json()["detail"]["invalid"]] == ["values.owners"]


def test_changing_the_case_type_rederives_the_checklist_and_updates_the_case_row(client: TestClient):
    headers, case_id = _two(client)
    assert "lap_bt_sanction_letter" in absent(checklist(client, headers, case_id))
    loan = lap_support.loan({"case_type": "balance_transfer", "loan_amount_inr": 8_500_000, "existing_lender": "Another Bank"})
    response = _put(client, headers, f"/api/lap/cases/{case_id}/loan", {"loan": loan, "reason": REASON})
    assert response.status_code == 200, response.text
    assert "lap_bt_sanction_letter" in items(checklist(client, headers, case_id))
    assert client.get(f"/api/cases/{case_id}", headers=headers).json()["case_type"] == "balance_transfer"
    (entry,) = _log(_root(client), case_id, "lap.loan.changed")
    assert entry["detail"]["changed"]["case_type"] == {"before": "fresh", "after": "balance_transfer"}


def test_a_value_the_case_type_hides_is_refused(client: TestClient):
    headers, case_id = _two(client)
    loan = lap_support.loan({"case_type": "fresh", "loan_amount_inr": 8_500_000, "existing_lender": "Another Bank"})
    assert _put(client, headers, f"/api/lap/cases/{case_id}/loan",
                {"loan": loan, "reason": REASON}).status_code == 422


def test_changing_the_main_applicant_updates_the_borrower_on_the_case(client: TestClient):
    headers, case_id = _two(client)
    new = {"name": "Meera Joshi-Rao", "profile": "senp", "pan": PAN_A}
    assert _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a1",
                {"values": new, "reason": REASON}).status_code == 200
    assert client.get(f"/api/cases/{case_id}", headers=headers).json()["borrower"] == "Meera Joshi-Rao"


def test_the_query_list_follows_a_change(client: TestClient):
    headers, case_id = _two(client)

    def needed() -> list[str]:
        rows = client.get(f"/api/cases/{case_id}/queries", headers=headers).json()
        return [q["text"] for q in rows if q["group"] == "documents_needed" and not q.get("resolved")]

    assert any("Form 16" in t and "Anil Joshi" in t for t in needed())
    new = lap_support.applicant({"name": "Anil Joshi", "role": "co_applicant", "profile": "non_earning"})
    assert _put(client, headers, f"/api/lap/cases/{case_id}/applicants/a2",
                {"values": new, "reason": REASON}).status_code == 200
    assert not any("Form 16" in t and "Anil Joshi" in t for t in needed())


def test_who_may_change_a_case(client: TestClient):
    headers, case_id = _two(client)
    new = lap_support.applicant({"name": "Anil Joshi", "role": "co_applicant", "profile": "senp"})
    path = f"/api/lap/cases/{case_id}/applicants/a2"
    assert _put(client, sign_in(client, ANALYST), path, {"values": new, "reason": REASON}).status_code == 200
    assert _put(client, sign_in(client, MANAGER), path, {"values": new, "reason": REASON}).status_code == 403
    assert client.put(path, json={"values": new, "reason": REASON}).status_code == 401


"""A loan against property case has business banking's later tabs (Financials and Policy, Outputs, Rating
and recommendation, Submission) and they run business banking's logic unchanged: once the case is sent to
credit review, each tab's endpoint answers for it as it does for a business banking case."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import ANALYST, RM, sign_in
from tests.test_lap_checklist import PAN_A, applicant, body, create

BBG_TABS = ["crossVerification", "policy", "outputs", "rating", "submission"]


def test_a_lap_case_lists_the_business_banking_tabs(client: TestClient):
    meta = client.get("/api/meta", headers=sign_in(client, RM)).json()
    lap = next(p for p in meta["products"] if p["id"] == "lap")
    assert all(tab in lap["tabs"] for tab in BBG_TABS)


def test_the_business_banking_steps_answer_for_a_lap_case_sent_to_credit_review(client: TestClient,
                                                                               published_data_root: Path):
    _, case_id = create(client, body([applicant("Meera Joshi", "senp", pan=PAN_A, monthly_income_inr=150_000)]),
                        published_data_root)
    analyst = sign_in(client, ANALYST)
    sent = client.post(f"/api/cases/{case_id}/assessment", json={"reason": "Sent to see the later steps"},
                       headers=analyst)
    assert sent.status_code == 200, sent.text
    for path in ("policy", "spread", "approving-authority", "cam", "pd-note"):
        response = client.get(f"/api/cases/{case_id}/{path}", headers=analyst)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text[:300]}"

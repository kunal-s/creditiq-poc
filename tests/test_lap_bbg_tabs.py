"""A loan against property case has business banking's later tabs (Financials and Policy, Outputs, Rating
and recommendation, Submission): once the case is sent to credit review, each tab's endpoint answers for it. The
Policy tab is the case's own (engine/lap/norms.py): its families and norms, and an approving authority from the loan
against property band; it runs no business banking ratio and states no working-capital figure."""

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
    policy = client.get(f"/api/cases/{case_id}/policy", headers=analyst).json()
    assert policy["product"] == "lap"
    ids = {n["id"] for n in policy["norms"]}
    assert "LN-08" in ids and not [i for i in ids if i.startswith(("FR-", "EL-", "DOC-"))]
    assert [g["family"] for g in policy["groups"]] == ["eligibility", "applicant", "bureau", "property", "legal",
                                                         "documentation"]
    authority = client.get(f"/api/cases/{case_id}/approving-authority", headers=analyst).json()
    assert authority["outcome"] == "determined" and authority["products"] == ["lap"]

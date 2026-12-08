"""Loan against property: the tabs a case shows by product (test plan TC-L12; config/app.yaml `products`
`tabs`). The tab list is configuration read through the meta endpoint; the stage progress of a product
neither counts nor points at the stages of the tabs it hides. Business banking has no list: every tab,
all six stages, as before."""

from __future__ import annotations

from fastapi.testclient import TestClient

from engine import progress
from engine.config import product_tabs
from tests.conftest import RM, new_case, sign_in
from tests.test_lap_checklist import applicant, body, create

# A loan against property case has every tab business banking has (config/app.yaml), so all six stages, and its
# own Verifications tab, which has no stage.
LAP_TABS = ["overview", "identity", "documents", "extraction", "completeness", "verifications", "crossVerification",
            "policy", "outputs", "rating", "submission", "comparison"]
HIDDEN_STAGES: set[str] = set()
SHOWN_STAGES = ["documents", "extraction", "completeness", "cross_verification", "policy", "outputs"]


def test_the_meta_lists_the_tabs_of_a_product_that_has_a_list(client: TestClient):
    products = {p["id"]: p for p in client.get("/api/meta", headers=sign_in(client, RM)).json()["products"]}
    assert products["lap"]["tabs"] == LAP_TABS
    assert products["bbg"]["tabs"] is None
    assert product_tabs("lap") == LAP_TABS and product_tabs("bbg") is None and product_tabs(None) is None


def test_a_lap_case_reports_only_the_stages_of_its_tabs(client: TestClient):
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried")]))
    got = client.get(f"/api/cases/{case_id}/progress", headers=headers).json()
    assert [s["key"] for s in got["stages"]] == SHOWN_STAGES
    assert got["stage"] not in {"Policy", "Outputs"}


def test_a_business_banking_case_still_reports_all_six(client: TestClient):
    headers = sign_in(client, RM)
    created = client.post("/api/cases", json=new_case(), headers=headers)
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]
    got = client.get(f"/api/cases/{case_id}/progress", headers=headers).json()
    assert {s["key"] for s in got["stages"]} >= HIDDEN_STAGES | set(SHOWN_STAGES)
    assert len(got["stages"]) == 6


def test_when_every_shown_stage_is_done_the_case_stays_at_the_last_one_it_shows():
    done = [progress.StageProgress(key=k, status="done") for k in SHOWN_STAGES]
    case = type("C", (), {"product": "lap"})()
    assert [s.key for s in progress._shown_stages(case, done)] == SHOWN_STAGES
    every = [progress.StageProgress(key=k, status="done") for k in
             ("documents", "extraction", "completeness", "cross_verification", "policy", "outputs")]
    assert len(progress._shown_stages(case, every)) == 6
    assert len(progress._shown_stages(type("C", (), {"product": "bbg"})(), every)) == 6

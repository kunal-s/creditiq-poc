"""Loan against property cross-checks (engine/lap/crosschecks.py; LAP FRD L-17 to L-22): each runs for each
applicant or property it concerns, on the documents matched to that applicant; a check whose documents are
not read for values says it could not run. Business banking runs none of them."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, crosschecks, db
from engine.configstore import reader
from tests.conftest import RM, sign_in
from tests.test_lap_checklist import PAN_A, PAN_B, applicant, body, create
from tests.triangulation import add_doc

LAP_RULES = {f"LX-{n:02d}" for n in range(1, 11)}


def _run(root: Path, case_id: str) -> dict[tuple[str, str | None], dict]:
    conn = db.connect(root)
    try:
        found = crosschecks.run(conn, root, cases.get_case(conn, case_id))
    finally:
        conn.close()
    return {(f.rule_id, f.scope): f.model_dump() for f in found}


def _case(client: TestClient, root: Path, *applicants: dict) -> str:
    return create(client, body(list(applicants)), root)[1]


def test_only_a_lap_case_runs_the_lap_rules(published_data_root: Path):
    checks = reader.load_crosschecks(published_data_root)
    assert {r.id for r in checks.rules_for("lap")} == LAP_RULES
    assert not LAP_RULES & {r.id for r in checks.rules_for("bbg")}


def test_a_pan_that_differs_on_an_applicants_own_document_fails_for_that_applicant(client: TestClient,
                                                                                 published_data_root: Path):
    case_id = _case(client, published_data_root,
                    applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234"),
                    applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B))
    # Matched to Meera by her Aadhaar digits, but it shows another PAN.
    add_doc(published_data_root, case_id, "identity_proof", {"aadhaar_last4": "1234", "pan": "ZZZPZ9999Z"})
    add_doc(published_data_root, case_id, "pan_card", {"pan": PAN_B, "person_name": "Anil Joshi"})
    found = _run(published_data_root, case_id)
    meera, anil = found[("LX-01", "Meera Joshi")], found[("LX-01", "Anil Joshi")]
    assert meera["outcome"] == "fail" and "ZZZPZ9999Z" in meera["explanation"] and PAN_A in meera["explanation"]
    assert anil["outcome"] == "pass"


def test_documents_of_someone_not_on_the_application_are_one_finding(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root, applicant("Ram Kumar", "non_earning"))
    add_doc(published_data_root, case_id, "director_kyc", {"pan": "ZZZPZ9999Z", "person_name": "Someone Else"})
    finding = _run(published_data_root, case_id)[("LX-04", None)]
    assert finding["outcome"] == "fail" and finding["query"]


def test_declared_income_far_from_the_return_fails_and_close_passes(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root,
                    applicant("Meera Joshi", "senp", pan=PAN_A, monthly_income_inr=100_000),
                    applicant("Anil Joshi", "sep", "co_applicant", pan=PAN_B, monthly_income_inr=100_000))
    add_doc(published_data_root, case_id, "income_tax_return",
            {"pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000})
    add_doc(published_data_root, case_id, "income_tax_return",
            {"pan": PAN_B, "assessment_year": "2026-27", "total_income": 1_150_000})
    found = _run(published_data_root, case_id)
    assert found[("LX-05", "Meera Joshi")]["outcome"] == "fail", "declared 12 lakh against 6 lakh in the return"
    assert found[("LX-05", "Anil Joshi")]["outcome"] == "pass", "within the configured 25%"


def test_a_bank_statement_in_someone_elses_name_fails(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root, applicant("Meera Joshi", "salaried", pan=PAN_A))
    add_doc(published_data_root, case_id, "bank_statement", {"account_holder_name": "Unrelated Traders"})
    assert _run(published_data_root, case_id)[("LX-07", None)]["outcome"] == "fail"


def test_checks_whose_documents_are_not_read_say_they_could_not_run(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root,
                    applicant("Meera Joshi", "salaried", pan=PAN_A, monthly_obligations_inr=20_000))
    found = _run(published_data_root, case_id)
    for rule, scope in (("LX-06", "Meera Joshi"), ("LX-08", "Meera Joshi"), ("LX-09", "Property 1 (Pune 411038)")):
        assert found[(rule, scope)]["outcome"] == "incomplete"
        assert "not read for values" in found[(rule, scope)]["explanation"]


def test_a_lap_case_shows_the_cross_verification_tab(client: TestClient):
    meta = client.get("/api/meta", headers=sign_in(client, RM)).json()
    lap = next(p for p in meta["products"] if p["id"] == "lap")
    assert "crossVerification" in lap["tabs"]

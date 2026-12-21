"""Loan against property cross-checks (engine/lap/crosschecks/; LAP FRD L-24): each runs for each applicant or
property it concerns, on the documents attributed to that applicant; a check whose documents are not on file or
not read for values says it could not run. Business banking runs none of them. The checks of one area each are in
tests/test_lap_crosschecks_identity.py, _income.py, _obligations.py and _property.py."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, crosschecks, db
from engine.configstore import reader
from tests.conftest import RM, sign_in
from tests.test_lap_checklist import PAN_A, PAN_B, applicant, body, create
from tests.triangulation import add_doc

LAP_RULES = {f"XL-{n:02d}" for n in range(1, 25)}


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
    meera, anil = found[("XL-20", "Meera Joshi")], found[("XL-20", "Anil Joshi")]
    assert meera["outcome"] == "fail" and "ZZZPZ9999Z" in meera["explanation"] and PAN_A in meera["explanation"]
    assert anil["outcome"] == "pass"


def test_documents_of_someone_not_on_the_application_are_one_finding(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root, applicant("Ram Kumar", "non_earning"))
    add_doc(published_data_root, case_id, "director_kyc", {"pan": "ZZZPZ9999Z", "person_name": "Someone Else"})
    finding = _run(published_data_root, case_id)[("XL-22", None)]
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
    assert found[("XL-23", "Meera Joshi")]["outcome"] == "fail", "declared 12 lakh against 6 lakh in the return"
    assert found[("XL-23", "Anil Joshi")]["outcome"] == "pass", "within the configured 25%"


def test_a_bank_statement_in_someone_elses_name_fails(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root, applicant("Meera Joshi", "salaried", pan=PAN_A))
    add_doc(published_data_root, case_id, "bank_statement", {"account_holder_name": "Unrelated Traders"})
    assert _run(published_data_root, case_id)[("XL-24", None)]["outcome"] == "fail"


def test_checks_whose_documents_are_not_on_file_name_them(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root,
                    applicant("Meera Joshi", "salaried", pan=PAN_A, monthly_obligations_inr=20_000))
    found = _run(published_data_root, case_id)
    for rule, scope in (("XL-04", "Meera Joshi"), ("XL-11", "Meera Joshi"), ("XL-13", "Property 1 (Pune 411038)")):
        assert found[(rule, scope)]["outcome"] == "incomplete", rule
        assert found[(rule, scope)]["missing"], rule
        assert "not on file" in found[(rule, scope)]["explanation"]


def test_a_lap_case_shows_the_cross_verification_tab(client: TestClient):
    meta = client.get("/api/meta", headers=sign_in(client, RM)).json()
    lap = next(p for p in meta["products"] if p["id"] == "lap")
    assert "crossVerification" in lap["tabs"]


def test_documents_in_the_name_of_an_applicants_own_business_agree_with_the_applicant(client: TestClient,
                                                                                    published_data_root: Path):
    """A proprietor's current account and Udyam certificate carry the trade name; attributed to the proprietor by
    the GSTIN and Udyam number on the form, they are the applicant's, not a stranger's or another spelling."""
    gstin, udyam = "27ABCDE1234F1Z5", "UDYAM-MH-18-0012345"
    case_id = _case(client, published_data_root,
                    applicant("Meera Joshi", "senp", pan=PAN_A, gstin=gstin, udyam=udyam))
    add_doc(published_data_root, case_id, "pan_card", {"pan": PAN_A, "person_name": "Meera Joshi"})
    add_doc(published_data_root, case_id, "bank_statement",
            {"account_holder_name": "JOSHI HARDWARE AND ELECTRICALS", "gstin": gstin})
    add_doc(published_data_root, case_id, "udyam_registration",
            {"enterprise_name": "Joshi Hardware and Electricals", "udyam_number": udyam})
    found = _run(published_data_root, case_id)
    assert found[("XL-24", None)]["outcome"] == "pass"
    assert found[("XL-01", "Meera Joshi")]["outcome"] == "pass"


def test_a_failed_figure_check_has_a_card_with_the_amount_and_key_figures(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root, applicant("Meera Joshi", "senp", pan=PAN_A, monthly_income_inr=100_000))
    add_doc(published_data_root, case_id, "income_tax_return",
            {"pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000})
    finding = _run(published_data_root, case_id)[("XL-23", "Meera Joshi")]
    assert finding["amount"] == 600_000 and finding["columns"]
    assert finding["highlights"] and finding["highlights"][0]["facts"]


def test_a_failed_check_without_an_amount_has_its_difference_in_words(client: TestClient, published_data_root: Path):
    case_id = _case(client, published_data_root, applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234"))
    add_doc(published_data_root, case_id, "pan_card", {"pan": "ZZZPZ9999Z", "name": "Meera Joshi", "aadhaar_last4": "1234"})
    finding = _run(published_data_root, case_id)[("XL-20", "Meera Joshi")]
    assert finding["outcome"] == "fail" and finding["amount"] is None and finding["mismatch"]

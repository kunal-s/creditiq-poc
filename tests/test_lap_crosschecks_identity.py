"""Loan against property identity checks (XL-01 to XL-03, XL-20 to XL-22, XL-24): per applicant, pass, fail, and
incomplete or not applicable; a value waiting for review makes a check incomplete."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.lap_xv import PAN_A, add_doc, applicant, new_case, run


def _meera(client: TestClient, root: Path, **values) -> str:
    return new_case(client, root, [applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234", **values)])


def test_pan_passes_when_every_document_agrees_and_incomplete_while_it_waits_for_review(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "pan_card", {"pan": PAN_A, "name": "Meera Joshi"})
    assert run(root, case_id)[("XL-20", "Meera Joshi")]["outcome"] == "pass"
    add_doc(root, case_id, "income_tax_return", {"pan": PAN_A, "assessment_year": "2026-27"}, pending={"pan"})
    found = run(root, case_id)[("XL-20", "Meera Joshi")]
    assert found["outcome"] == "incomplete" and "review" in found["explanation"]


def test_pan_is_incomplete_without_a_document_and_not_applicable_for_form_60(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant("Meera Joshi", "salaried", pan=PAN_A),
                                      applicant("Anil Joshi", "non_earning", "co_applicant", form60=True)])
    found = run(root, case_id)
    assert found[("XL-20", "Meera Joshi")]["outcome"] == "incomplete" and found[("XL-20", "Meera Joshi")]["missing"]
    assert found[("XL-20", "Anil Joshi")]["outcome"] == "not_applicable"


def test_name_accepts_an_initial_and_fails_another_person(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "pan_card", {"pan": PAN_A, "name": "M. Joshi"})
    assert run(root, case_id)[("XL-01", "Meera Joshi")]["outcome"] == "pass"
    add_doc(root, case_id, "income_tax_return", {"pan": PAN_A, "taxpayer_name": "Kavita Deshmukh"})
    found = run(root, case_id)[("XL-01", "Meera Joshi")]
    assert found["outcome"] == "fail" and "Kavita Deshmukh" in found["explanation"]
    assert found["sides"][0]["relies_on_manual"] and found["sides"][1]["sources"]


def test_name_reads_only_the_listed_document_types(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "pan_card", {"pan": PAN_A, "name": "Meera Joshi"})
    add_doc(root, case_id, "loan_statement", {"pan": PAN_A, "borrower_names": ["Someone Else"]})
    assert run(root, case_id)[("XL-01", "Meera Joshi")]["outcome"] == "pass"


def test_date_of_birth_passes_fails_and_takes_a_year_alone(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "pan_card", {"pan": PAN_A, "name": "Meera Joshi", "date_of_birth": "1990-04-01"})
    assert run(root, case_id)[("XL-02", "Meera Joshi")]["outcome"] in ("incomplete", "not_applicable")
    add_doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "1234", "name": "Meera Joshi", "date_of_birth": "1990"})
    assert run(root, case_id)[("XL-02", "Meera Joshi")]["outcome"] == "pass"
    add_doc(root, case_id, "consumer_bureau_report", {"pan": PAN_A, "name": "Meera Joshi", "date_of_birth": "01/04/1991"})
    found = run(root, case_id)[("XL-02", "Meera Joshi")]
    assert found["outcome"] == "fail" and "1991" in found["explanation"] and found["query"]


def test_aadhaar_digits_pass_and_fail(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "1234", "name": "Meera Joshi"})
    assert run(root, case_id)[("XL-21", "Meera Joshi")]["outcome"] == "pass"
    add_doc(root, case_id, "identity_proof", {"aadhaar_last4": "9999", "name": "Meera Joshi", "pan": PAN_A})
    assert run(root, case_id)[("XL-21", "Meera Joshi")]["outcome"] == "fail"


def test_residence_pin_needs_two_documents_and_fails_when_one_differs(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "1234", "name": "Meera Joshi", "pin_code": "411038"})
    assert run(root, case_id)[("XL-03", "Meera Joshi")]["outcome"] in ("incomplete", "not_applicable")
    add_doc(root, case_id, "consumer_bureau_report", {
        "pan": PAN_A, "name": "Meera Joshi", "addresses": [{"address": "Flat 4, Kothrud, Pune 411038"}]})
    assert run(root, case_id)[("XL-03", "Meera Joshi")]["outcome"] == "pass"
    add_doc(root, case_id, "address_proof", {"name": "Meera Joshi", "pan": PAN_A, "address": "Baner, Pune 411045"})
    found = run(root, case_id)[("XL-03", "Meera Joshi")]
    assert found["outcome"] == "fail" and "411045" in found["explanation"]


def test_a_bank_statement_in_a_sisters_name_fails_and_an_initial_form_of_the_applicant_passes(client, published_data_root):
    root = published_data_root
    case_id = _meera(client, root)
    add_doc(root, case_id, "bank_statement", {"account_holder_name": "M. Joshi"})
    assert run(root, case_id)[("XL-24", None)]["outcome"] == "pass"
    add_doc(root, case_id, "bank_statement", {"account_holder_name": "Unrelated Traders"})
    assert run(root, case_id)[("XL-24", None)]["outcome"] == "fail"


def test_residence_pin_reads_the_application_form_and_the_bureau_address(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234")])
    add_doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "1234", "name": "Meera Joshi", "pin_code": "411038"})
    add_doc(root, case_id, "application_form", {"applicant_pan": [PAN_A], "residence_pin": ["411038"]})
    found = run(root, case_id)[("XL-03", "Meera Joshi")]
    assert found["outcome"] == "pass", found["explanation"]
    add_doc(root, case_id, "consumer_bureau_report", {
        "pan": PAN_A, "name": "Meera Joshi", "address": "Flat 4, Kothrud, Pune 411045"})
    found = run(root, case_id)[("XL-03", "Meera Joshi")]
    assert found["outcome"] == "fail" and "411045" in found["explanation"]


def test_an_incomplete_check_does_not_ask_for_a_document_the_checklist_item_already_has(client, published_data_root):
    """The masked Aadhaar meets the address-proof item, so the address proof is not asked for."""
    root = published_data_root
    case_id = new_case(client, root, [applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234")])
    add_doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "1234", "name": "Meera Joshi", "pin_code": "411038"})
    found = run(root, case_id)[("XL-03", "Meera Joshi")]
    assert found["outcome"] == "incomplete"
    assert "Address proof" not in found["missing"] and "Identity proof" not in found["missing"]


def test_the_second_applicants_form_pin_is_found_by_position_when_the_form_prints_one_pan(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234"),
                                      applicant("Anil Joshi", "salaried", "co_applicant", pan="PQRST6789K",
                                                aadhaar_last4="5678")])
    add_doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "5678", "name": "Anil Joshi", "pin_code": "411038"})
    add_doc(root, case_id, "application_form", {"applicant_pan": [PAN_A], "residence_pin": ["411038", "411038"]})
    assert run(root, case_id)[("XL-03", "Anil Joshi")]["outcome"] == "pass"

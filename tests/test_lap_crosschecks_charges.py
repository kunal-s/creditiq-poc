"""Loan against property checks XL-16 (charges on a property) and XL-19 (the field investigation): pass, fail,
incomplete, not applicable and a value awaiting review. Every name is fictional."""

from __future__ import annotations

import itertools

import pytest

from tests.lap_xv import add_doc, applicant, new_case, run

_pans = itertools.count(1)
PROPERTY = "Property 1 (Pune 411038)"
NAME = "Meera Joshi"
LENDER = "Silverleaf Housing Finance"
EC_ROWS = [{"date": "2018-03-12", "nature": "Mortgage deed", "executant": NAME, "holder": LENDER, "document": "1204/2018",
            "amount": 4_500_000, "remarks": ""}]
CERSAI_ROWS = [{"lender": LENDER, "type": "Mortgage", "amount": 4_500_000, "date": "2018-03-14", "status": "Active"}]


def _person(profile: str = "salaried") -> dict:
    """A PAN is on one case only."""
    return applicant(NAME, profile, pan=f"ABCDE{4000 + next(_pans)}F")


def _case(client, root, case_type="fresh", **loan) -> str:
    return new_case(client, root, [_person()], case_type=case_type, **loan)


def _ec(root, case_id, rows, **extra) -> str:
    return add_doc(root, case_id, "encumbrance_certificate", {
        "property_description": "Flat 402, Sunrise Towers, Kothrud, Pune 411038", "issue_date": "2026-09-01",
        "encumbrances": rows, **extra})


def _cersai(root, case_id, rows, **extra) -> str:
    return add_doc(root, case_id, "cersai_search_report", {"search_date": "2026-09-01", "charges": rows, **extra})


def _title(root, case_id, said: str = "Nil") -> str:
    return add_doc(root, case_id, "title_search_report", {"encumbrances_found": said, "opinion": "Clear"})


def _found(root, case_id, rule="XL-16", scope=PROPERTY) -> dict:
    return run(root, case_id)[(rule, scope)]


# --- XL-16 ---


def test_a_charge_of_the_lender_taken_over_is_explained(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, "balance_transfer", existing_lender=LENDER, existing_outstanding_inr=4_000_000)
    _ec(root, case_id, EC_ROWS)
    _cersai(root, case_id, CERSAI_ROWS)
    _title(root, case_id, f"Mortgage to {LENDER}, to be released on takeover")
    found = _found(root, case_id)
    assert found["outcome"] == "pass" and "loan to be taken over" in found["explanation"]


def test_a_property_with_no_charge_passes(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _ec(root, case_id, [])
    _cersai(root, case_id, [], charges_found=0)
    _title(root, case_id)
    assert _found(root, case_id)["outcome"] == "pass"


def test_a_released_charge_passes_by_its_release_entry_or_its_status(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _ec(root, case_id, [{**EC_ROWS[0], "holder": "Peninsula Home Finance"},
                        {"date": "2025-06-02", "nature": "Release of mortgage", "executant": "Peninsula Home Finance",
                         "holder": "Peninsula Home Finance", "document": "881/2025", "amount": "", "remarks": ""}])
    _cersai(root, case_id, [{**CERSAI_ROWS[0], "lender": "Peninsula Home Finance", "status": "Satisfied"}])
    _title(root, case_id)
    assert _found(root, case_id)["outcome"] == "pass"


def test_a_subsisting_charge_nothing_explains_fails_and_blocks(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _ec(root, case_id, EC_ROWS)
    found = _found(root, case_id)
    assert found["outcome"] == "fail" and found["blocking"] and LENDER in found["explanation"] and found["query"]


def test_a_declared_loan_of_the_lender_explains_its_charge(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "application_form", {"existing_loans_declared": [{"lender": LENDER, "emi": 31_000}]})
    _ec(root, case_id, EC_ROWS)
    _cersai(root, case_id, CERSAI_ROWS)
    _title(root, case_id)
    assert _found(root, case_id)["outcome"] == "pass"


def test_a_sale_entry_is_not_a_charge(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _ec(root, case_id, [{**EC_ROWS[0], "nature": "Sale deed", "holder": "Rohan Kulkarni"}])
    _cersai(root, case_id, [], charges_found=0)
    _title(root, case_id)
    assert _found(root, case_id)["outcome"] == "pass"


def test_the_title_search_report_states_a_charge_in_words(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "title_search_report", {"encumbrances_found": f"Mortgage to {LENDER}, subsisting"})
    assert _found(root, case_id)["outcome"] == "fail"
    other = _case(client, root, "balance_transfer", existing_lender=LENDER, existing_outstanding_inr=4_000_000)
    _ec(root, other, [])
    _cersai(root, other, [], charges_found=0)
    add_doc(root, other, "title_search_report", {"encumbrances_found": f"Mortgage to {LENDER}, subsisting"})
    assert _found(root, other)["outcome"] == "pass"



@pytest.mark.parametrize("said", [
    "Nil. No mortgage, charge, lien, attachment or lis pendens is registered against the property.",
    "No encumbrance, mortgage or charge found for the period searched",
    "Free from all encumbrances",
])
def test_a_title_search_saying_no_charge_in_words_that_name_charges_is_not_a_charge(client, published_data_root, said):
    root = published_data_root
    case_id = _case(client, root)
    _ec(root, case_id, [])
    _cersai(root, case_id, [], charges_found=0)
    _title(root, case_id, said)
    assert _found(root, case_id)["outcome"] == "pass"


def test_a_no_charge_statement_with_an_exception_is_still_a_charge(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _title(root, case_id, f"Nil, save a mortgage by deposit of title deeds in favour of {LENDER}")
    assert _found(root, case_id)["outcome"] == "fail"

def test_documents_on_file_but_unread_are_incomplete_and_missing_ones_are_named(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    assert _found(root, case_id)["outcome"] == "incomplete"
    named = _found(root, case_id)["missing"]
    assert {"Encumbrance certificate", "CERSAI search report"} <= set(named)
    add_doc(root, case_id, "encumbrance_certificate", {})
    found = _found(root, case_id)
    assert found["outcome"] == "incomplete" and "not read" in found["explanation"]


def test_a_charge_value_awaiting_review_makes_it_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, "balance_transfer", existing_lender=LENDER, existing_outstanding_inr=4_000_000)
    _ec(root, case_id, EC_ROWS)
    _cersai(root, case_id, CERSAI_ROWS)
    add_doc(root, case_id, "title_search_report", {"encumbrances_found": "Nil"}, pending={"encumbrances_found"})
    assert _found(root, case_id)["outcome"] == "incomplete"


# --- XL-19 ---


def _fi(root, case_id, **fields) -> str:
    return add_doc(root, case_id, "fi_report", {
        "applicant_name": NAME, "fi_type": "Residence verification", "address_verified": "Flat 402, Kothrud, Pune",
        "pin": "411038", "occupation": "Salaried, software engineer", "years_at_address": 4, "outcome": "Positive",
        **fields})


def _declared(root, case_id) -> None:
    add_doc(root, case_id, "aadhaar_masked", {"name": NAME, "pin_code": "411038", "address": "Kothrud, Pune 411038"})


def test_a_visit_that_bears_the_application_out_passes(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _declared(root, case_id)
    _fi(root, case_id)
    assert _found(root, case_id, "XL-19", NAME)["outcome"] == "pass"


def test_a_visit_to_another_pin_fails(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _declared(root, case_id)
    _fi(root, case_id, pin="411001")
    found = _found(root, case_id, "XL-19", NAME)
    assert found["outcome"] == "fail" and "411001" in found["explanation"] and found["query"]
    assert not found["blocking"]


def test_a_negative_or_refer_outcome_is_a_finding(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _fi(root, case_id, outcome="Refer")
    found = _found(root, case_id, "XL-19", NAME)
    assert found["outcome"] == "fail" and "refer" in found["explanation"]


def test_an_occupation_that_does_not_fit_the_profile_fails(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _fi(root, case_id, occupation="Runs a grocery shop")
    assert _found(root, case_id, "XL-19", NAME)["outcome"] == "fail"
    named = _case(client, root)
    add_doc(root, named, "salary_slip", {"employer_name": "Harbourline Analytics Private Limited"})
    _fi(root, named, occupation="Works at Harbourline Analytics")
    assert _found(root, named, "XL-19", NAME)["outcome"] == "pass"


def test_an_office_visit_is_held_against_the_business_address(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [_person("senp")])
    add_doc(root, case_id, "udyam_registration", {"address": "Plot 4, MIDC, Pune 411019"})
    _fi(root, case_id, fi_type="Office verification", pin="411019", occupation="Manufacturer of fasteners")
    assert _found(root, case_id, "XL-19", NAME)["outcome"] == "pass"
    other = new_case(client, root, [_person("senp")])
    add_doc(root, other, "udyam_registration", {"address": "Plot 4, MIDC, Pune 411019"})
    _fi(root, other, fi_type="Office verification", pin="411038", occupation="Manufacturer of fasteners")
    assert _found(root, other, "XL-19", NAME)["outcome"] == "fail"


def test_without_a_report_it_waits_for_one_it_is_proposed_and_does_not_apply_otherwise(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    assert _found(root, case_id, "XL-19", NAME)["outcome"] == "not_applicable"
    unpaid = new_case(client, root, [_person("non_earning")])
    assert ("XL-19", NAME) not in run(root, unpaid), "no field investigation is proposed for them"


def test_a_report_on_file_but_unread_is_incomplete_and_a_value_awaiting_review_too(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "fi_report", {"applicant_name": NAME})
    assert _found(root, case_id, "XL-19", NAME)["outcome"] == "incomplete"
    other = _case(client, root)
    _declared(root, other)
    add_doc(root, other, "fi_report", {"applicant_name": NAME, "fi_type": "Residence", "pin": "411038",
                                       "outcome": "Positive"}, pending={"outcome"})
    assert _found(root, other, "XL-19", NAME)["outcome"] == "incomplete"


# --- XL-16 on tables as the reader gives them: a line that wraps in a cell comes as a row of its own ---

WRAPPED_EC = [
    {"nature": "transaction"},
    {"date": "12/05/2022", "document": "KLP3-4127-2022", "executant": "Aurum Developers", "holder": NAME,
     "nature": "Sale deed"},
    {"date": "17/06/2022", "document": "KLP3-5188-2022 2,40,00,000 Subsisting", "executant": NAME,
     "holder": "Private Limited Larkspur Capital", "nature": "Mortgage (deed of"},
    {"executant": "Engineering Works", "holder": "Finance Limited", "nature": "mortgage and loan"},
    {"date": "Certified that the registers of this office have been searched", "executant": "Private Limited",
     "nature": "agreement)"},
]


def test_a_charge_whose_holder_wraps_over_two_rows_is_matched_to_the_lender_taken_over(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, "balance_transfer", existing_lender="Larkspur Capital Finance Limited",
                    existing_outstanding_inr=24_000_000)
    _ec(root, case_id, WRAPPED_EC)
    _cersai(root, case_id, [{"asset_id": "100021502944", "lender": "Larkspur Capital Finance", "status": "creation Subsisting",
                             "type": "Mortgage of 2,40,00,000"}, {"lender": "Limited", "type": "immovable property"}])
    _title(root, case_id, "Mortgage (deed of mortgage and loan agreement) in favour of Larkspur Capital")
    found = _found(root, case_id)
    assert found["outcome"] == "pass" and "loan to be taken over" in found["explanation"]


def test_a_mortgage_the_bank_released_by_a_release_deed_it_executed_is_released(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _ec(root, case_id, [
        {"date": "14/06/2019", "document": "4472/2019 65,00,000 Registered", "executant": NAME, "holder": "Peninsula Union",
         "nature": "Mortgage of the"},
        {"holder": "Bank", "nature": "house (housing loan)"},
        {"date": "02/04/2025", "document": "1892/2025 Released", "executant": "Peninsula Union Bank", "holder": NAME,
         "nature": "Release of mortgage"}])
    _cersai(root, case_id, [{"asset_id": "100014406990", "lender": "Peninsula Union Bank", "status": "creation Satisfied",
                             "type": "Mortgage"}])
    _title(root, case_id, "Mortgage of the house (housing loan) in favour of Peninsula Union Bank dated")
    assert _found(root, case_id)["outcome"] == "pass"


def test_the_charge_of_the_existing_loan_a_top_up_is_on_is_explained(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, "top_up", existing_lender="Alderwood Finserv Limited", existing_outstanding_inr=5_400_000)
    _ec(root, case_id, [
        {"date": "12/09/2023", "document": "KVP2-6870-2023 60,00,000 Subsisting", "executant": NAME,
         "holder": "Waghmare Alderwood Finserv", "nature": "Mortgage (deed of"},
        {"holder": "Limited", "nature": "mortgage and loan"}])
    _cersai(root, case_id, [{"asset_id": "100022715619", "lender": "Alderwood Finserv Limited",
                             "status": "creation Subsisting", "type": "Mortgage"}])
    _title(root, case_id, "Mortgage (deed of mortgage and loan agreement) in favour of Alderwood Finserv")
    found = _found(root, case_id)
    assert found["outcome"] == "pass" and "top-up" in found["explanation"]


def test_a_wrapped_charge_of_a_lender_the_case_does_not_know_still_fails(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, "balance_transfer", existing_lender="Larkspur Capital Finance Limited",
                    existing_outstanding_inr=24_000_000)
    _ec(root, case_id, [{**row, "holder": row.get("holder", "").replace("Larkspur Capital", "Quillfeather")}
                        if "holder" in row else row for row in WRAPPED_EC])
    assert _found(root, case_id)["outcome"] == "fail"


def test_a_lender_read_into_the_executant_column_still_explains_its_charge(client, published_data_root):
    # The reader can put the holder's words in the column beside it: "Meera Nitin Joshi and Silverleaf Housing" /
    # "Nitin Prabhakar Joshi Finance Limited" as the executant, the holder left empty.
    root = published_data_root
    case_id = _case(client, root, "bt_top_up", existing_lender=LENDER, existing_outstanding_inr=4_500_000)
    _ec(root, case_id, [
        {"date": "20/08/2018", "document": "SHP4-6340-2018 45,00,000 Subsisting",
         "executant": f"{NAME} and Silverleaf Housing", "nature": "Mortgage (deed of"},
        {"executant": "Nitin Prabhakar Joshi Finance Limited", "nature": "mortgage and loan agreement)"}])
    _cersai(root, case_id, CERSAI_ROWS)
    _title(root, case_id, "Mortgage (deed of mortgage and loan agreement) in favour of Silverleaf Housing")
    assert _found(root, case_id)["outcome"] == "pass"

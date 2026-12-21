"""Loan against property property checks (XL-13 to XL-15): the owners on the title document against the application,
the owner's name across the documents, and the address, for each property."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, crosschecks, db, facts
from engine.lap.crosschecks.view import view
from tests.lap_xv import PAN_A, PAN_B, add_doc, applicant, new_case, run

SCOPE = "Property 1 (Pune 411038)"
ADDRESS = "Flat 402, Wing C, Sunrise Towers, Kothrud, Pune 411038"


def _case(client: TestClient, root: Path, *names: str) -> str:
    people = [applicant("Meera Joshi", "salaried", pan=PAN_A)]
    people += [applicant(n, "salaried", "co_applicant", pan=PAN_B) for n in names]
    return new_case(client, root, people)


def _deed(root: Path, case_id: str, buyers: list[str], **extra) -> str:
    return add_doc(root, case_id, "property_title", {
        "instrument": "SALE DEED", "buyer_names": buyers, "seller_names": ["Rohan Kulkarni"],
        "property_description": ADDRESS, **extra})


def test_buyers_who_are_the_owners_on_the_application_pass(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _deed(root, case_id, ["Meera Joshi"])
    assert run(root, case_id)[("XL-13", SCOPE)]["outcome"] == "pass"


def test_a_buyer_not_on_the_application_fails_and_blocks(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _deed(root, case_id, ["Meera Joshi", "Kavita Deshmukh"])
    found = run(root, case_id)[("XL-13", SCOPE)]
    assert found["outcome"] == "fail" and found["blocking"] and "Kavita Deshmukh" in found["explanation"]


def test_a_declared_owner_who_is_not_a_buyer_fails(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _deed(root, case_id, ["Kavita Deshmukh"])
    found = run(root, case_id)[("XL-13", SCOPE)]
    assert found["outcome"] == "fail" and "Meera Joshi is declared an owner" in found["explanation"]


def test_the_current_title_is_the_deed_whose_buyers_are_not_a_later_seller(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "property_title", {"buyer_names": ["Rohan Kulkarni"], "seller_names": ["Sunil Patil"],
                                              "property_description": ADDRESS, "registration_date": "12/03/2010"})
    _deed(root, case_id, ["Meera Joshi"], registration_date="05/06/2021")
    assert run(root, case_id)[("XL-13", SCOPE)]["outcome"] == "pass"


def test_unread_buyers_are_incomplete_and_a_missing_deed_names_the_document(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    found = run(root, case_id)[("XL-13", SCOPE)]
    assert found["outcome"] == "incomplete" and found["missing"]
    add_doc(root, case_id, "property_title", {"instrument": "SALE DEED", "property_description": ADDRESS})
    found = run(root, case_id)[("XL-13", SCOPE)]
    assert found["outcome"] == "incomplete" and "not read" in found["explanation"]


def test_buyers_waiting_for_review_make_the_check_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "property_title", {"buyer_names": ["Meera Joshi"]}, pending={"buyer_names[0]"})
    assert run(root, case_id)[("XL-13", SCOPE)]["outcome"] == "incomplete"


def test_owner_names_agree_across_the_documents_and_fail_for_another_name(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _deed(root, case_id, ["Meera Joshi"])
    add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Meera Joshi", "property_address": ADDRESS})
    add_doc(root, case_id, "valuation_report", {"owner_names": ["Meera Joshi"], "property_address": ADDRESS})
    assert run(root, case_id)[("XL-14", SCOPE)]["outcome"] == "pass"
    add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Sunil Kondapalli", "property_address": ADDRESS})
    found = run(root, case_id)[("XL-14", SCOPE)]
    assert found["outcome"] == "fail" and "Sunil Kondapalli" in found["explanation"]


def test_owner_names_fall_back_to_the_declared_owners_when_no_buyer_is_read(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Sunil Kondapalli", "property_address": ADDRESS})
    found = run(root, case_id)[("XL-14", SCOPE)]
    assert found["outcome"] == "fail" and "the application" in found["explanation"]


def test_property_address_passes_on_one_pin_and_fails_on_another(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _deed(root, case_id, ["Meera Joshi"])
    add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Meera Joshi", "property_address": ADDRESS})
    assert run(root, case_id)[("XL-15", SCOPE)]["outcome"] == "pass"
    add_doc(root, case_id, "valuation_report", {"property_address": "Flat 402, Wing C, Sunrise Towers, Pune 411057"})
    found = run(root, case_id)[("XL-15", SCOPE)]
    assert found["outcome"] == "fail" and "411057" in found["explanation"]


def test_a_unit_number_is_flagged_only_when_both_documents_print_the_same_kind(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _deed(root, case_id, ["Meera Joshi"])
    add_doc(root, case_id, "property_tax_receipt", {"property_address": "Shop No. 7, Sunrise Towers, Pune 411038"})
    assert run(root, case_id)[("XL-15", SCOPE)]["outcome"] == "pass"
    add_doc(root, case_id, "valuation_report", {"property_address": "Flat No. 405, Sunrise Towers, Pune 411038"})
    found = run(root, case_id)[("XL-15", SCOPE)]
    assert found["outcome"] == "fail" and "flat number" in found["explanation"]


# --- Two properties with an owner in common: each document is its own property's (engine/lap/attribution.py) ---

FLAT, PLOT = "Property 1 (Kaveripur 413207)", "Property 2 (Kaveripur 413208)"
FLAT_ADDRESS = "Flat No. 302, C Wing, Parijat Apartments, Gat No. 88/1B, CTS No. 2210, Station Road, Kaveripur, Maharashtra 413207"
PLOT_ADDRESS = "Plot No. 17, Shivneri Layout, Gat No. 231/2, Wadgaon Road, Kaveripur, Maharashtra 413208"
SON, FATHER = "Sanjay Dattatray Waghmare", "Dattatray Bhagwan Waghmare"


def _flat_and_plot(client: TestClient, root: Path) -> str:
    people = [applicant(SON, "senp", pan=PAN_A), applicant(FATHER, "non_earning", "owner_only")]
    places = [{"city": "Kaveripur", "pin": "413207", "property_type": "residential_flat", "owners": ["a1", "a2"]},
              {"city": "Kaveripur", "pin": "413208", "property_type": "plot", "owners": ["a1"]}]
    return new_case(client, root, people, places)


def _documents_of(root: Path, case_id: str) -> dict[str, set[str]]:
    """Each property's documents, as the cross-checks attribute them."""
    conn = db.connect(root)
    try:
        case = cases.get_case(conn, case_id)
        v = view(crosschecks.Context(root, case, facts.compute(conn, root, case)))
    finally:
        conn.close()
    return {key: {d.id for d in docs} for key, docs in v.by_property.items()}


def test_each_document_of_two_properties_goes_to_the_property_it_describes(client, published_data_root):
    root = published_data_root
    case_id = _flat_and_plot(client, root)
    flat = {
        "deed": add_doc(root, case_id, "property_title", {"buyer_names": [SON, FATHER], "seller_names": ["Vilas Deshpande"]}),
        "receipt": add_doc(root, case_id, "property_tax_receipt", {
            "assessee_name": f"{SON} and D. B. Waghmare",
            "property_address": "Flat No. 302, C Wing, Parijat Apartments, Gat No. 88/1B, Station Road, Kaveripur"}),
        "valuation": add_doc(root, case_id, "valuation_report", {"owner_names": [SON, FATHER],
                                                                 "property_address": FLAT_ADDRESS}),
        "noc": add_doc(root, case_id, "society_noc", {"member_names": f"Mr. {SON} and Mr. {FATHER}",
                                                      "flat_number": "Flat No. 302, C Wing"}),
        "ec": add_doc(root, case_id, "encumbrance_certificate", {
            "property_description": "Residential flat, Flat No. 302, C Wing, Parijat Apartments, Gat No. 88/1B, CTS No. 2210"}),
    }
    plot = {
        "receipt": add_doc(root, case_id, "property_tax_receipt", {
            "assessee_name": SON, "property_address": "Plot No. 17, Shivneri Layout, Gat No. 231/2, Wadgaon Road, Kaveripur 413208"}),
        "valuation": add_doc(root, case_id, "valuation_report", {"owner_names": [SON], "property_address": PLOT_ADDRESS}),
        "ec": add_doc(root, case_id, "encumbrance_certificate", {
            "property_description": "Plot (non-agricultural, in an approved layout), Plot No. 17, Shivneri Layout, Gat No. 231/2,"}),
    }
    found = _documents_of(root, case_id)
    assert found.get("p1", set()) == set(flat.values())
    assert found.get("p2", set()) == set(plot.values())
    checks = run(root, case_id)
    for rule in ("XL-14", "XL-15"):
        assert checks[(rule, FLAT)]["outcome"] == "pass", (rule, checks[(rule, FLAT)]["explanation"])
        assert checks[(rule, PLOT)]["outcome"] == "pass", (rule, checks[(rule, PLOT)]["explanation"])
    assert checks[("XL-13", FLAT)]["outcome"] == "pass"


def test_with_two_properties_a_document_in_a_strangers_name_still_goes_to_the_property_its_pin_names(client,
                                                                                                    published_data_root):
    root = published_data_root
    case_id = _flat_and_plot(client, root)
    stray = add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Vilas Madhukar Deshpande",
                                                            "property_address": FLAT_ADDRESS})
    assert stray in _documents_of(root, case_id).get("p1", set())
    found = run(root, case_id)[("XL-14", FLAT)]
    assert found["outcome"] == "fail" and "Vilas Madhukar Deshpande" in found["explanation"]

"""Loan against property: a pasted RM message pre-fills the form (docs/lap-functional-requirements.md L-02.1;
plan §6 Phase 5).

The parser reads vocabulary from config/lap_prefill.yaml with the primitives of business banking's
(engine/proposal.py). What is tested: each proposed value carries the place it was read, a value the message
does not support is not proposed, two readings are unclear, an identifier is flagged and never corrected, and
the answer is the same each time. Every name and number is fictional."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from engine.lap import prefill, prefill_config
from tests.conftest import RM, sign_in

MESSAGE = (
    "Hi, need LAP for Meera Joshi (business, PAN ABCPJ1234K), BT of existing loan from HDFC 40L + top-up 45L "
    "for business expansion, 15 years. Co-applicant Anil Joshi (husband), salaried, salary 1.5L per month, "
    "EMI 21,400. Property: 2BHK flat in Pune 411038, CTS 123, society Shanti, value 1.28 Cr, self-occupied "
    "residence. Application ID LA0012345."
)


def values(text: str) -> dict[tuple[str, int, str], dict]:
    result = prefill.propose(text)
    return {(v.section, v.row, v.field): {"value": v.value, "status": v.status, "note": v.note,
                                           "text": text[v.span.start:v.span.end] if v.span else None,
                                           "candidates": [c.value for c in v.candidates]} for v in result.values}


def test_a_message_proposes_the_loan_the_people_and_the_property():
    found = values(MESSAGE)
    expected = {
        ("loan", 0, "case_type"): "bt_top_up",
        ("loan", 0, "bt_amount_inr"): 4_000_000,
        ("loan", 0, "topup_amount_inr"): 4_500_000,
        ("loan", 0, "loan_amount_inr"): 8_500_000,
        ("loan", 0, "tenor_months"): 180,
        ("loan", 0, "end_use"): "business_expansion",
        ("loan", 0, "application_id"): "LA0012345",
        ("applicants", 0, "name"): "Meera Joshi",
        ("applicants", 0, "pan"): "ABCPJ1234K",
        ("applicants", 0, "profile"): "senp",
        ("applicants", 1, "name"): "Anil Joshi",
        ("applicants", 1, "role"): "co_applicant",
        ("applicants", 1, "relationship"): "spouse",
        ("applicants", 1, "profile"): "salaried",
        ("applicants", 1, "monthly_income_inr"): 150_000,
        ("applicants", 1, "monthly_obligations_inr"): 21_400,
        ("properties", 0, "property_type"): "residential_flat",
        ("properties", 0, "occupancy"): "self_occupied_residence",
        ("properties", 0, "declared_value_inr"): 12_800_000,
        ("properties", 0, "pin"): "411038",
        ("properties", 0, "city"): "Pune",
    }
    assert {key: found[key]["value"] for key in expected} == expected
    assert all(found[key]["status"] == "found" for key in expected)


def test_each_value_carries_the_words_it_was_read_from():
    found = values(MESSAGE)
    assert found[("loan", 0, "tenor_months")]["text"] == "15 years"
    assert found[("loan", 0, "bt_amount_inr")]["text"] == "40L"
    assert found[("applicants", 0, "pan")]["text"] == "ABCPJ1234K"
    assert found[("applicants", 1, "monthly_income_inr")]["text"] == "1.5L"
    assert found[("properties", 0, "declared_value_inr")]["text"] == "1.28 Cr"
    assert found[("properties", 0, "city")]["text"] == "Pune"
    assert all(v["text"] for v in found.values() if v["status"] != "unclear")


def test_a_total_made_of_the_parts_says_so():
    note = values(MESSAGE)[("loan", 0, "loan_amount_inr")]["note"]
    assert note and "added together" in note


def test_what_the_message_does_not_say_is_not_proposed():
    found = values("Please check LAP for Rakesh Jain, loan 60 lakhs")
    assert found[("loan", 0, "loan_amount_inr")]["value"] == 6_000_000
    assert found[("applicants", 0, "name")]["value"] == "Rakesh Jain"
    assert not {k for k in found if k[2] in {"pan", "tenor_months", "pin", "city", "property_type", "end_use",
                                             "application_id", "declared_value_inr", "occupancy"}}


def test_a_single_person_with_an_honorific_is_the_main_applicant():
    found = values("Fresh loan against shop. Mr Rakesh Jain wants 60 lakhs for 10 years. Shop in Surat 395003 "
                   "worth Rs 1,20,00,000. Rental income 40,000 pm. PAN ABCPD5678F")
    assert found[("applicants", 0, "name")]["value"] == "Rakesh Jain"
    assert found[("loan", 0, "case_type")]["value"] == "fresh"
    assert found[("loan", 0, "tenor_months")]["value"] == 120
    assert found[("applicants", 0, "other_income")]["value"] == ["rental"]
    assert found[("applicants", 0, "monthly_income_inr")]["value"] == 40_000
    assert found[("properties", 0, "property_type")]["value"] == "commercial_shop"
    assert found[("properties", 0, "declared_value_inr")]["value"] == 12_000_000
    assert not any(row for (_, row, _) in found if row > 0)


def test_an_annual_income_is_turned_into_a_month_and_says_so():
    found = values("Mr Rakesh Jain, salaried, salary 18 lakh per annum")
    assert found[("applicants", 0, "monthly_income_inr")]["value"] == 150_000
    assert "per year" in (found[("applicants", 0, "monthly_income_inr")]["note"] or "")


def test_two_readings_are_unclear_each_with_its_place():
    found = values("Loan for Mr Rakesh Jain. Needs 60 lakhs, maybe 75 lakhs")
    amount = found[("loan", 0, "loan_amount_inr")]
    assert amount["status"] == "unclear" and amount["value"] is None
    assert sorted(amount["candidates"]) == [6_000_000, 7_500_000]
    cities = values("Flat in Pune 411038 and a plot at Nashik 422001")
    assert cities[("properties", 0, "pin")]["status"] == "unclear"
    assert sorted(cities[("properties", 0, "pin")]["candidates"]) == ["411038", "422001"]


def test_a_pan_that_is_not_one_is_flagged_and_never_corrected():
    found = values("Mr Rakesh Jain PAN ABCPD5678 loan 60 lakhs")
    pan = found[("applicants", 0, "pan")]
    assert pan["status"] == "invalid" and pan["value"] == "ABCPD5678"
    assert pan["note"] and "not corrected" in pan["note"]


def test_a_forwarded_header_and_a_quoted_reply_are_not_read():
    text = ("From: sales@example.test\nSubject: LAP for Mr Rakesh Jain, 60 lakhs\n\nNeed LAP, 60 lakhs\n"
            "> earlier: loan 99 lakhs\n")
    result = prefill.propose(text)
    amount = next(v for v in result.values if v.field == "loan_amount_inr")
    assert amount.value == 6_000_000 and amount.status == "found"
    assert {s.kind for s in result.stripped} >= {"header", "quoted"}


def test_the_same_message_gives_the_same_answer_with_its_hash():
    first, second = prefill.propose(MESSAGE), prefill.propose(MESSAGE)
    assert first == second
    assert len(first.text_sha256) == 64


def test_the_endpoint_reads_a_message_and_stores_nothing(client: TestClient):
    headers = sign_in(client, RM)
    response = client.post("/api/lap/proposals", json={"text": MESSAGE}, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert {"text_sha256", "values", "stripped"} == set(body)
    amount = next(v for v in body["values"] if v["field"] == "loan_amount_inr")
    assert amount["value"] == 8_500_000 and amount["span"]["start"] < amount["span"]["end"]
    assert client.get("/api/cases", headers=headers).json() == []


def test_the_endpoint_needs_a_session_and_a_message(client: TestClient):
    assert client.post("/api/lap/proposals", json={"text": "x"}).status_code == 401
    headers = sign_in(client, RM)
    assert client.post("/api/lap/proposals", json={"text": ""}, headers=headers).status_code == 422
    assert client.post("/api/lap/proposals", json={"text": "x" * 20_001}, headers=headers).status_code == 422


def test_a_word_list_naming_an_option_the_form_does_not_offer_stops_the_engine(tmp_path, monkeypatch):
    raw = yaml.safe_load(prefill_config.PATH.read_text(encoding="utf-8"))
    raw["property_types"]["castle"] = ["castle"]
    bad = tmp_path / "lap_prefill.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(prefill_config, "PATH", bad)
    with pytest.raises(prefill_config.PrefillConfigError, match="'castle' is not an option of property_types"):
        prefill_config.load_vocabulary.__wrapped__()


def test_a_missing_word_list_stops_the_engine(tmp_path, monkeypatch):
    raw = yaml.safe_load(prefill_config.PATH.read_text(encoding="utf-8"))
    del raw["request_words"]
    bad = tmp_path / "lap_prefill.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(prefill_config, "PATH", bad)
    with pytest.raises(prefill_config.PrefillConfigError, match="request_words is missing"):
        prefill_config.load_vocabulary.__wrapped__()


def test_a_value_belongs_to_the_person_named_before_it_in_its_sentence():
    # The salary and the instalment follow Rohan Mehta in his sentence; Priya Mehta, named in the next
    # sentence, is nearer to them in characters but is not who they belong to.
    found = values("New LAP login. Mr Rohan Mehta, salaried, PAN AAAPM1234Q, monthly salary 2.5 lakh, existing EMI "
                   "20,000. Wife Priya Mehta as co-applicant. Fresh loan of 60 lakh for 180 months against a "
                   "residential flat in Pune 411038, self-occupied, market value 1.2 Cr.")
    assert found[("applicants", 0, "name")]["value"] == "Rohan Mehta"
    assert found[("applicants", 0, "monthly_income_inr")]["value"] == 250_000
    assert found[("applicants", 0, "monthly_obligations_inr")]["value"] == 20_000
    assert ("applicants", 1, "monthly_income_inr") not in found
    assert found[("applicants", 1, "name")]["value"] == "Priya Mehta"
    assert found[("applicants", 1, "relationship")]["value"] == "spouse"


RM_EMAIL = (
    "Subject: LAP proposal - Mrs. Kavita Rao and Mr. Sunil Rao\n\n"
    "Applicant: Mrs. Kavita Rao, salaried, manager at Zenith Software Private Limited, gross monthly salary Rs 1,80,000, "
    "PAN ABCPR1234D\n"
    "Co-applicant: Mr. Sunil Rao (spouse), self-employed professional, consultant, monthly income about Rs 90,000, "
    "PAN BCDPR2345E, existing EMIs Rs 12,500 a month\n\n"
    "Requirement: balance transfer of the existing home loan from Lakeview Housing Finance Limited (loan a/c LHF/22/9, "
    "outstanding Rs 30,00,000, EMI Rs 35,000) with a top-up of Rs 20,00,000; total Rs 50,00,000 for 120 months.\n"
    "Property: residential flat, Flat No. 12, Rose Apartments, Plot No. 9, Hill Road, Ridgeville, Goa 403001; "
    "owned by Kavita Rao and Sunil Rao; self-occupied (own business); market value about Rs 90,00,000.\n\n"
    "Documents attached:\n- 01_Application_Form.pdf\n- 36_Medical_Registration_Sunil.pdf\n- 40_Plot_Deed.pdf\n"
)


def test_an_organisation_is_never_proposed_as_a_person():
    found = values(RM_EMAIL)
    assert {k[1] for k in found if k[0] == "applicants"} == {0, 1}
    assert not any(v["value"] and "Finance" in str(v["value"]) for k, v in found.items() if k[2] == "name")
    lender = found[("loan", 0, "existing_lender")]
    assert lender["value"] == "Lakeview Housing Finance Limited" and lender["text"] == lender["value"]
    assert "Limited" not in str(values("Applicant: Mr Dev Shah, loan from Orchid Bank Ltd")[("applicants", 0, "name")]["value"])


def test_the_values_on_a_persons_own_line_belong_to_that_person():
    found = values(RM_EMAIL)
    assert found[("applicants", 0, "pan")]["value"] == "ABCPR1234D"
    assert found[("applicants", 1, "pan")]["value"] == "BCDPR2345E"
    assert found[("applicants", 0, "monthly_income_inr")]["value"] == 180_000
    assert found[("applicants", 1, "monthly_income_inr")]["value"] == 90_000
    assert found[("applicants", 1, "monthly_obligations_inr")]["value"] == 12_500
    assert ("applicants", 0, "monthly_obligations_inr") not in found, "the transferred loan's EMI is nobody's obligation"
    assert all(found[k]["status"] == "found" for k in found if k[0] == "applicants")


def test_each_person_gets_the_profile_and_the_role_of_their_line():
    found = values(RM_EMAIL)
    assert found[("applicants", 0, "role")]["value"] == "applicant"
    assert found[("applicants", 1, "role")]["value"] == "co_applicant"
    assert found[("applicants", 0, "profile")]["value"] == "salaried"
    assert found[("applicants", 1, "profile")]["value"] == "sep"
    business = values("Applicant: Mr Om Patil, self-employed (business), GSTIN 27ABCPP1234A1Z5, trader\n"
                      "Co-applicant: Mrs Ila Patil (wife), non-earning, PAN ABCPP9999K")
    assert business[("applicants", 0, "profile")]["value"] == "senp"
    assert business[("applicants", 0, "gstin")]["value"] == "27ABCPP1234A1Z5"
    assert business[("applicants", 1, "profile")]["value"] == "non_earning"
    assert business[("applicants", 1, "pan")]["value"] == "ABCPP9999K"


def test_a_balance_transfer_with_a_top_up_proposes_its_parts_and_the_stated_total():
    found = values(RM_EMAIL)
    assert found[("loan", 0, "case_type")]["value"] == "bt_top_up"
    assert found[("loan", 0, "existing_outstanding_inr")]["value"] == 3_000_000
    assert found[("loan", 0, "bt_amount_inr")]["value"] == 3_000_000
    assert found[("loan", 0, "topup_amount_inr")]["value"] == 2_000_000
    total = found[("loan", 0, "loan_amount_inr")]
    assert total["value"] == 5_000_000 and total["status"] == "found" and total["text"] == "Rs 50,00,000"
    assert values("Applicant: Mr Om Patil. Top-up Rs 10 lakh, then Rs 25 lakh more")[("loan", 0, "topup_amount_inr")]["value"] == 1_000_000


def test_the_property_gets_its_city_type_and_owners():
    found = values(RM_EMAIL)
    assert found[("properties", 0, "city")]["value"] == "Ridgeville" and found[("properties", 0, "city")]["status"] == "found"
    assert found[("properties", 0, "pin")]["value"] == "403001"
    assert found[("properties", 0, "property_type")]["value"] == "residential_flat"
    assert found[("properties", 0, "occupancy")]["value"] == "self_occupied_business"
    assert found[("properties", 0, "owners")]["value"] == ["a1", "a2"]
    one = values("Applicant: Mr Om Patil\nCo-applicant: Mrs Ila Patil (wife)\n"
                 "Property: residential independent house, Plot No. 4, Green Colony, Nashik, Maharashtra 422001; "
                 "owned by Om Patil.")
    assert one[("properties", 0, "property_type")]["value"] == "residential_house"
    assert one[("properties", 0, "owners")]["value"] == ["a1"]
    assert one[("properties", 0, "city")]["value"] == "Nashik"
    outside = values("Applicant: Mr Om Patil\nProperty: flat, Pune 411001, owned by Om Patil and Reema Kulkarni")
    assert outside[("properties", 0, "owners")]["value"] == ["a1"]
    assert outside[("properties", 0, "other_owners")]["value"] == ["Reema Kulkarni"]


def test_the_list_of_attached_files_is_not_read():
    found = values(RM_EMAIL)
    assert ("loan", 0, "end_use") not in found
    assert found[("properties", 0, "property_type")]["status"] == "found"


def test_two_places_for_the_property_stay_unclear():
    found = values("Applicant: Mr Om Patil\nProperty: shop in Pune 411001 and another at Nashik 422001")
    assert found[("properties", 0, "pin")]["status"] == "unclear"


PACK = Path(__file__).resolve().parents[1] / "workflow" / "test-pack-lap-samples"


@pytest.mark.parametrize("case", sorted(p.name for p in PACK.glob("case-*")) if PACK.exists() else [])
def test_the_pack_emails_propose_what_each_case_says(case):
    text = (PACK / case / "00_Sourcing_Email.txt").read_text(encoding="utf-8")
    truth = json.loads((PACK / case / "case.json").read_text(encoding="utf-8"))
    found = values(text)
    expected: dict[tuple[str, int, str], object] = {}
    for f in ("case_type", "loan_amount_inr", "tenor_months", "end_use", "existing_lender",
              "existing_outstanding_inr", "bt_amount_inr", "topup_amount_inr"):
        if f in truth["loan"]:
            expected[("loan", 0, f)] = truth["loan"][f]
    for row, person in enumerate(truth["applicants"]):
        for f in ("role", "profile", "pan", "monthly_income_inr", "relationship", "aadhaar_last4", "monthly_obligations_inr"):
            if f in person:
                expected[("applicants", row, f)] = person[f]
    for row, place in enumerate(truth["properties"]):
        for f in ("city", "pin", "property_type", "occupancy", "declared_value_inr", "owners"):
            expected[("properties", row, f)] = place[f]
    wrong = {k: (found.get(k, {}).get("value"), v) for k, v in expected.items() if found.get(k, {}).get("value") != v}
    assert not wrong, wrong
    assert {k[1] for k in found if k[0] == "applicants"} == set(range(len(truth["applicants"])))
    assert {k[1] for k in found if k[0] == "properties"} == set(range(len(truth["properties"])))


# A company that owns the property is not read as an owner: the reader proposes no organisation as an applicant.
COMPANY_OWNER = "case-4-tankariya-company-office-bt"


@pytest.mark.parametrize("case", [
    pytest.param(name, marks=pytest.mark.xfail(strict=True, reason="a company named as the owner is not read"))
    if name == COMPANY_OWNER else name
    for name in (sorted(p.name for p in PACK.glob("case-*")) if PACK.exists() else [])])
def test_the_pack_emails_propose_each_property_as_its_own_row(case):
    text = (PACK / case / "00_Sourcing_Email.txt").read_text(encoding="utf-8")
    truth = json.loads((PACK / case / "case.json").read_text(encoding="utf-8"))
    found = values(text)
    expected = {("properties", row, f): place[f] for row, place in enumerate(truth["properties"])
                for f in ("city", "pin", "property_type", "occupancy", "declared_value_inr", "owners")}
    wrong = {k: (found.get(k, {}).get("value"), v) for k, v in expected.items() if found.get(k, {}).get("value") != v}
    assert not wrong, wrong
    assert {k for k in found if k[0] == "properties" and k[2] != "other_owners"} == set(expected)
    assert all(found[k]["status"] == "found" for k in expected)


TWO_PROPERTIES = (
    "Applicant: Mr. Om Patil, self-employed (business), PAN ABCPP1234K\n"
    "Co-applicant: Mrs. Ila Patil (wife), salaried\n\n"
    "Requirement: fresh loan against property, Rs 60,00,000 for 120 months.\n"
    "Property: residential flat, Flat No. 4, Green Heights, Station Road, Nashik, Maharashtra 422001; owned by "
    "Om Patil and Ila Patil; self-occupied residence; market value about Rs 80,00,000.\n"
    "Property: commercial shop, Shop No. 9, Market Yard, Satara, Maharashtra 415001; owned by Om Patil; rented; "
    "market value about Rs 45,00,000.\n"
)


def test_each_property_line_is_its_own_property():
    found = values(TWO_PROPERTIES)
    first = {f: found[("properties", 0, f)]["value"] for f in
             ("property_type", "occupancy", "declared_value_inr", "pin", "city", "owners")}
    second = {f: found[("properties", 1, f)]["value"] for f in
              ("property_type", "occupancy", "declared_value_inr", "pin", "city", "owners")}
    assert first == {"property_type": "residential_flat", "occupancy": "self_occupied_residence",
                     "declared_value_inr": 8_000_000, "pin": "422001", "city": "Nashik", "owners": ["a1", "a2"]}
    assert second == {"property_type": "commercial_shop", "occupancy": "rented", "declared_value_inr": 4_500_000,
                      "pin": "415001", "city": "Satara", "owners": ["a1"]}
    assert all(v["status"] == "found" for k, v in found.items() if k[0] == "properties")
    # Each value is read on its own property's line, never on the other's.
    lines = TWO_PROPERTIES.splitlines()
    for row, line in ((0, lines[4]), (1, lines[5])):
        for k, v in found.items():
            if k[:2] == ("properties", row):
                assert v["text"] and v["text"] in line, (k, v["text"])
    assert found[("loan", 0, "loan_amount_inr")]["value"] == 6_000_000


def test_numbered_property_lines_and_a_wrapped_line_are_read_each_as_one_property():
    found = values("Applicant: Mr Om Patil\n"
                   "Property 1: plot, Plot No. 17, Shivneri Layout, Wadgaon Road,\n"
                   "  Satara, Maharashtra 415002; owned by Om Patil; vacant; value Rs 30,00,000\n"
                   "Property 2: industrial shed, Gat No. 12, MIDC, Satara, Maharashtra 415004; owned by Om Patil; "
                   "rented; value Rs 1,20,00,000\n"
                   "Regards,\nRM")
    assert [found[("properties", r, "pin")]["value"] for r in (0, 1)] == ["415002", "415004"]
    assert [found[("properties", r, "property_type")]["value"] for r in (0, 1)] == ["plot", "industrial"]
    assert [found[("properties", r, "occupancy")]["value"] for r in (0, 1)] == ["vacant", "rented"]
    assert [found[("properties", r, "declared_value_inr")]["value"] for r in (0, 1)] == [3_000_000, 12_000_000]
    assert [found[("properties", r, "city")]["value"] for r in (0, 1)] == ["Satara", "Satara"]


def test_a_propertys_own_labelled_lines_go_on_describing_it_and_another_label_ends_it():
    found = values("Applicant: Mr Om Patil\n"
                   "Property 1: residential flat, Green Heights, Nashik, Maharashtra 422001\n"
                   "Owners: Om Patil\nMarket value: Rs 80,00,000\nOccupancy: self-occupied residence\n"
                   "Property 2: shop, Satara, Maharashtra 415001\nOwned by: Om Patil\nValue: Rs 45,00,000\n"
                   "Requirement: fresh loan against property, Rs 60,00,000 for 120 months, rented out shop as security\n")
    first = {f: found[("properties", 0, f)]["value"] for f in ("pin", "owners", "declared_value_inr", "occupancy")}
    second = {f: found[("properties", 1, f)]["value"] for f in ("pin", "owners", "declared_value_inr")}
    assert first == {"pin": "422001", "owners": ["a1"], "declared_value_inr": 8_000_000,
                     "occupancy": "self_occupied_residence"}
    assert second == {"pin": "415001", "owners": ["a1"], "declared_value_inr": 4_500_000}
    assert ("properties", 1, "occupancy") not in found, "the requirement's words are not the second property's"
    assert found[("loan", 0, "loan_amount_inr")]["value"] == 6_000_000


def test_a_labelled_line_that_names_no_property_takes_no_row():
    found = values("Applicant: Mr Om Patil\n"
                   "Security: as below\n"
                   "Property: flat, Nashik, Maharashtra 422001; owned by Om Patil; value Rs 50,00,000\n"
                   "Property: shop, Satara, Maharashtra 415001; owned by Om Patil; value Rs 20,00,000\n")
    assert {k[1] for k in found if k[0] == "properties"} == {0, 1}
    assert found[("properties", 0, "pin")]["value"] == "422001"
    assert found[("properties", 1, "pin")]["value"] == "415001"


def test_no_more_properties_are_proposed_than_the_form_holds():
    lines = [f"Property: flat, Pune, Maharashtra 41100{n}; value Rs {n}0,00,000" for n in range(1, 6)]
    found = values("Applicant: Mr Om Patil\n" + "\n".join(lines))
    rows = {k[1] for k in found if k[0] == "properties"}
    assert rows == {0, 1, 2}
    assert [found[("properties", r, "pin")]["value"] for r in sorted(rows)] == ["411001", "411002", "411003"]


def test_an_address_never_yields_an_applicant():
    found = values("Applicant: Mr Om Patil, PAN ABCPP1234K\nCo-applicant: Mrs Ila Patil (wife)\n"
                   "Property: residential house, H.No. 8-2/14, Plot No. 14, Road No. 6, Sri Ramana Colony, Saketpuri, "
                   "Nashik, Maharashtra 422001; owned by Om Patil")
    assert {k[1] for k in found if k[0] == "applicants"} == {0, 1}
    assert values("Applicant: Mr Om Patil\nProperty: flat in Green Nagar, Pune 411001")[("applicants", 0, "name")]["value"] == "Om Patil"
    assert not [k for k in values("Mr Om Patil, flat at Shiv Layout Colony, Pune 411001") if k[0] == "applicants" and k[1] > 0]


def test_an_instalment_on_the_co_applicants_line_is_the_co_applicants():
    found = values("Applicant: Mr Om Patil, salaried, gross monthly salary Rs 2,00,000\n"
                   "Co-applicant: Mrs Ila Patil (wife), salaried, gross monthly salary Rs 1,00,000, existing EMIs Rs 14,200 a month")
    assert found[("applicants", 1, "monthly_obligations_inr")]["value"] == 14_200
    assert ("applicants", 0, "monthly_obligations_inr") not in found


def test_an_aadhaar_gives_only_its_last_four_digits():
    for said in ("Aadhaar XXXX XXXX 4418", "Aadhaar ending 4418", "Aadhaar no. xxxx-xxxx-4418", "Aadhaar last 4 digits 4418"):
        found = values(f"Applicant: Mr Om Patil, PAN ABCPP1234K, {said}\nCo-applicant: Mrs Ila Patil (wife), Aadhaar XXXX XXXX 7731")
        assert found[("applicants", 0, "aadhaar_last4")]["value"] == "4418", said
        assert found[("applicants", 1, "aadhaar_last4")]["value"] == "7731"
    whole = values("Applicant: Mr Om Patil, Aadhaar 1234 5678 4418")
    assert ("applicants", 0, "aadhaar_last4") not in whole, "a full number is never taken, not even its last four"


def test_no_instalments_on_a_persons_line_proposes_zero_for_that_person():
    for said in ("no existing EMIs", "no EMIs", "nil EMIs", "no loans"):
        found = values(f"Applicant: Mr Om Patil, salaried, {said}\n"
                       "Co-applicant: Mrs Ila Patil (wife), salaried, existing EMIs Rs 9,000 a month")
        assert found[("applicants", 0, "monthly_obligations_inr")]["value"] == 0, said
        assert found[("applicants", 1, "monthly_obligations_inr")]["value"] == 9_000


def test_an_application_id_ending_in_six_digits_is_not_a_pin_code():
    text = ("Please find below a proposal sourced at Riverside branch (Application ID LAPAPP/2026/118204).\n"
            "Property: residential flat, Flat 12, Lake View, Riverside, Maharashtra 411947; value about Rs 80,00,000.\n"
            "A second note: the society office is at Riverside-411948 annexe.")
    got = values(text)[("properties", 0, "pin")]
    assert got["status"] == "unclear" and got["value"] is None          # two PINs printed: a person chooses
    text = text.split("\nA second note")[0]
    got = values(text)[("properties", 0, "pin")]
    assert (got["status"], got["value"], got["text"]) == ("found", "411947", "411947")

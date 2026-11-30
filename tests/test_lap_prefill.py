"""Loan against property: a pasted RM message pre-fills the form (docs/lap-functional-requirements.md L-02.1;
plan §6 Phase 5).

The parser reads vocabulary from config/lap_prefill.yaml with the primitives of business banking's
(engine/proposal.py). What is tested: each proposed value carries the place it was read, a value the message
does not support is not proposed, two readings are unclear, an identifier is flagged and never corrected, and
the answer is the same each time. Every name and number is fictional."""

from __future__ import annotations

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

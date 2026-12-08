"""Loan against property: the document checklist made after the case is created
(docs/lap-functional-requirements.md L-06, L-03.8; plan worked examples §7; test plan TC-L15 to TC-L21,
TC-L24). Business banking's checklist is held unchanged by tests/test_bbg_checklist_snapshot.py; here,
that a business-banking case reads exactly as before beside a LAP case.

Documents are filed straight into the store (tests/triangulation.py): what is tested is which item a
document satisfies, not how it was read. Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine import cases, db, policy, queries, reads, recalculation
from engine.completeness import applicable_items
from engine.config import option_ids
from engine.configstore import reader, writer
from engine.configstore.schema import LapItemDef, LapPendingType, cross_check
from engine.contracts import LapApplicant, LapCaseDetail
from engine.lap.checklist import derive
from engine.lap.config import load_lap_config
from tests import lap_support
from tests.conftest import ANALYST, RM, new_case, set_as_of, sign_in
from tests.triangulation import add_doc

PAN_A = "ABCDE1234F"
PAN_B = "PQRST6789K"
AS_OF = "2026-09-29"
SALARIED_SET = {"lap_salary_slips", "lap_form_16", "lap_salary_certificate", "lap_salary_account_statements"}
BUSINESS_SET = {"lap_itr", "lap_financials_latest", "lap_financials_previous", "lap_business_bank_statements"}
# The foreclosure letter is not asked for (the bank does not require it).
BT_ITEMS = {"lap_bt_sanction_letter", "lap_bt_loan_statement", "lap_bt_repayment_schedule", "lap_bt_document_list"}
KYC = {"lap_pan_individual", "lap_identity_proof", "lap_address_proof"}
PROPERTY_ITEMS = {"lap_title_deed", "lap_title_chain", "lap_property_tax", "lap_occupancy_certificate",
                  "lap_approved_plan", "lap_valuation_report", "lap_title_search_report",
                  "lap_encumbrance_certificate", "lap_cersai_search"}


def applicant(name: str, profile: str | None, role: str | None = None, **values) -> dict:
    row = {"name": name, **({"profile": profile} if profile else {}), **({"role": role} if role else {})}
    return {**row, **values}


def body(applicants: list[dict], properties: list[dict] | None = None, case_type: str = "fresh") -> dict:
    places = properties if properties is not None else [{"city": "Pune", "pin": "411038"}]
    return {
        "loan": lap_support.loan({"case_type": case_type, "loan_amount_inr": 8_500_000}),
        "applicants": [{"key": f"a{n}", "values": lap_support.applicant(v)} for n, v in enumerate(applicants, start=1)],
        "properties": [{"key": f"p{n}", "values": lap_support.prop(v)} for n, v in enumerate(places, start=1)],
    }


def create(client: TestClient, payload: dict, root: Path | None = None) -> tuple[dict, str]:
    headers = sign_in(client, RM)
    response = client.post("/api/lap/cases", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    if root is not None:
        set_as_of(root, case_id, AS_OF)
    return headers, case_id


def checklist(client: TestClient, headers: dict, case_id: str) -> dict:
    response = client.get(f"/api/cases/{case_id}/checklist", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def items(readiness: dict) -> dict[str, dict]:
    return {i["item_id"]: i for i in readiness["items"]}


def absent(readiness: dict) -> dict[str, dict]:
    return {i["item_id"]: i for i in readiness["not_applicable"]}


def of(found: dict[str, dict], key: str) -> set[str]:
    """The item ids asked of one applicant or property, without its key."""
    return {i.split(":")[0] for i in found if i.endswith(f":{key}")}


# --- §7 and TC-L16: a salaried main applicant ---


def test_a_salaried_applicant_is_asked_for_salary_documents_and_not_business_ones(client: TestClient):
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")]))
    r = checklist(client, headers, case_id)
    found, skipped = items(r), absent(r)
    assert SALARIED_SET | KYC | {"lap_consumer_bureau", "lap_signature_proof"} <= of(found, "a1")
    assert not BUSINESS_SET & of(found, "a1")
    assert skipped["lap_itr:a1"]["reason"] == "Anil Joshi is salaried"
    assert skipped["lap_itr:a1"]["group"] == "Anil Joshi · Applicant"
    slips = found["lap_salary_slips:a1"]
    assert slips["name"] == "Salary slips, latest three months" and "Anil Joshi" in slips["request"]
    assert slips["request"] == "Salary slips of Anil Joshi for the latest three months"
    assert (slips["stage"], slips["blocking"], slips["status"]) == ("login", True, "missing")
    assert r["provisional"] is False


def test_the_checklist_is_grouped_by_applicant_then_property_then_the_case(client: TestClient):
    payload = body([applicant("Meera Joshi", "senp", gstin="27ABCDE1234F1Z5"),
                    applicant("Anil Joshi", "salaried", "co_applicant")])
    headers, case_id = create(client, payload)
    r = checklist(client, headers, case_id)
    assert r["groups"] == ["Meera Joshi · Applicant", "Anil Joshi · Co-applicant", "Property 1 · Pune 411038",
                           "Case documents"]
    sections = [i["section"] for i in r["items"]]
    assert sections == sorted(sections, key=r["groups"].index), "items run group by group"
    assert {n["group"] for n in r["not_applicable"]} <= set(r["groups"])
    # Within a group, the LAP sections' order: KYC before income, income before banking.
    meera = [i["item_id"].split(":")[0] for i in r["items"] if i["section"] == "Meera Joshi · Applicant"]
    assert meera.index("lap_pan_individual") < meera.index("lap_itr") < meera.index("lap_business_bank_statements")
    assert [i["item_id"] for i in r["items"] if i["section"] == "Case documents"] == ["lap_application_form"]


# --- TC-L17: each applicant their own documents ---


def test_a_self_employed_applicant_and_a_salaried_co_applicant_each_get_their_own_named_items(client: TestClient):
    payload = body([applicant("Meera Joshi", "senp", gstin="27ABCDE1234F1Z5"),
                    applicant("Anil Joshi", "salaried", "co_applicant")])
    headers, case_id = create(client, payload)
    found = items(checklist(client, headers, case_id))
    assert BUSINESS_SET | {"lap_gst_returns", "lap_business_proof"} <= of(found, "a1")
    assert not SALARIED_SET & of(found, "a1")
    assert SALARIED_SET <= of(found, "a2") and not BUSINESS_SET & of(found, "a2")
    assert "Meera Joshi" in found["lap_itr:a1"]["request"]
    assert found["lap_form_16:a2"]["name"] == "Form 16, latest year" and "Anil Joshi" in found["lap_form_16:a2"]["request"]


def test_gst_returns_are_asked_only_of_a_business_with_a_gstin(client: TestClient):
    headers, case_id = create(client, body([applicant("Meera Joshi", "senp")]))
    r = checklist(client, headers, case_id)
    assert "lap_gst_returns:a1" not in items(r)
    assert absent(r)["lap_gst_returns:a1"]["reason"] == "Meera Joshi has no GSTIN on the application"


# --- TC-L18: a non-individual ---


def test_a_partnership_firm_is_asked_for_its_deed_authority_and_partners(client: TestClient):
    firm = applicant("Joshi Traders", "non_individual", constitution="partnership", gstin="27ABCDE1234F1Z5")
    headers, case_id = create(client, body([firm]))
    r = checklist(client, headers, case_id)
    asked = of(items(r), "a1")
    assert {"lap_pan_entity", "lap_constitution_documents", "lap_authorised_signatory", "lap_entity_people",
            "lap_commercial_bureau"} | BUSINESS_SET <= asked
    assert not KYC & asked and "lap_consumer_bureau" not in asked
    assert absent(r)["lap_identity_proof:a1"]["reason"] == "Joshi Traders is non-individual"


def test_a_non_earning_applicant_gets_kyc_and_bureau_but_no_income_or_banking(client: TestClient):
    payload = body([applicant("Meera Joshi", "senp"), applicant("Kamala Joshi", "non_earning", "co_applicant")])
    headers, case_id = create(client, payload)
    asked = of(items(checklist(client, headers, case_id)), "a2")
    assert KYC | {"lap_consumer_bureau"} <= asked
    sections = {i.section for i in reader.load_checklist_taxonomy(_root(client)).lap.items if i.id in asked}
    assert not sections & {"Income", "Banking", "Other income"}


def test_a_property_owner_only_gives_kyc_but_no_signature_or_bureau(client: TestClient):
    payload = body([applicant("Meera Joshi", "salaried"), applicant("Ravi Joshi", "salaried", "owner_only")])
    headers, case_id = create(client, payload)
    r = checklist(client, headers, case_id)
    assert KYC <= of(items(r), "a2")
    assert absent(r)["lap_signature_proof:a2"]["reason"] == "Ravi Joshi is a property owner only"
    assert "lap_consumer_bureau:a2" in absent(r)


def test_an_applicant_without_a_profile_is_asked_for_nothing_that_depends_on_one(client: TestClient):
    payload = body([applicant("Meera Joshi", "salaried"), applicant("Ravi Joshi", None, "guarantor")])
    headers, case_id = create(client, payload)
    r = checklist(client, headers, case_id)
    assert absent(r)["lap_pan_individual:a2"]["reason"] == "Ravi Joshi has no profile on the application"
    assert r["provisional"] is False, "only the main applicant's profile decides that"


# --- TC-L19: the case type ---


@pytest.mark.parametrize("case_type", ["balance_transfer", "bt_top_up"])
def test_a_balance_transfer_asks_for_the_existing_lenders_documents(client: TestClient, case_type: str):
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")], case_type=case_type))
    r = checklist(client, headers, case_id)
    found = items(r)
    assert BT_ITEMS <= set(found)
    assert {found[i]["section"] for i in BT_ITEMS} == {"Case documents"}
    assert found["lap_bt_document_list"]["stage"] == "pre_disbursal"
    assert "lap_bt_foreclosure_letter" not in found and "lap_bt_foreclosure_letter" not in absent(r)
    assert not BT_ITEMS & set(absent(r))


@pytest.mark.parametrize(("case_type", "label"), [("fresh", "Fresh"), ("top_up", "Top-up")])
def test_without_a_balance_transfer_its_items_are_not_applicable_with_the_reason(client: TestClient, case_type,
                                                                                  label):
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")], case_type=case_type))
    r = checklist(client, headers, case_id)
    assert not BT_ITEMS & set(items(r))
    assert {absent(r)[i]["reason"] for i in BT_ITEMS} == {f"the case is {label}"}
    assert {absent(r)[i]["group"] for i in BT_ITEMS} == {"Case documents"}


# --- TC-L20: properties ---


def test_two_properties_each_get_the_property_papers_and_only_a_flat_the_society_noc(client: TestClient):
    places = [{"city": "Pune", "pin": "411038", "property_type": "residential_flat"},
              {"city": "Nashik", "property_type": "residential_house"}]
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")], places))
    r = checklist(client, headers, case_id)
    found = items(r)
    assert of(found, "p1") == PROPERTY_ITEMS | {"lap_society_noc"}
    assert of(found, "p2") == PROPERTY_ITEMS
    assert found["lap_title_deed:p2"]["name"] == "Title deed" and "Property 2 (Nashik" in found["lap_title_deed:p2"]["request"]
    assert found["lap_title_deed:p1"]["section"] == "Property 1 · Pune 411038"
    assert found["lap_title_deed:p1"]["request"] == "Registered sale or conveyance deed of Property 1 (Pune 411038)"
    assert absent(r)["lap_society_noc:p2"]["reason"] == "Property 2 is recorded as residential independent house"


def test_a_property_without_a_type_is_not_asked_for_the_society_noc(client: TestClient, published_data_root: Path):
    # A property needs its type before a case is created (config/lap_intake.yaml); a case made before that rule
    # may have none, and its checklist still says why the society NOC is not asked for.
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")], [{"pin": "411038"}]))
    conn = db.connect(published_data_root)
    try:
        conn.execute('UPDATE lap_properties SET "values" = ? WHERE case_id = ? AND key = ?',
                     (json.dumps({"pin": "411038", "owners": ["a1"]}), case_id, "p1"))
        conn.commit()
    finally:
        conn.close()
    r = checklist(client, headers, case_id)
    assert absent(r)["lap_society_noc:p1"]["reason"] == "no property type is given for Property 1"
    assert "Property 1 · 411038" in r["groups"]


# --- TC-L21: other income ---


def test_rental_income_on_the_second_applicant_asks_them_for_the_rent_documents(client: TestClient):
    payload = body([applicant("Meera Joshi", "senp"),
                    applicant("Anil Joshi", "salaried", "co_applicant", other_income=["rental"])])
    headers, case_id = create(client, payload)
    r = checklist(client, headers, case_id)
    assert {"lap_rent_agreement", "lap_rent_credits"} <= of(items(r), "a2")
    assert absent(r)["lap_rent_agreement:a1"]["reason"] == "Meera Joshi declares no rental income"
    assert absent(r)["lap_agricultural_income:a2"]["reason"] == "Anil Joshi declares no agricultural income"


# --- TC-L24: whose document it is (L-03.8) ---


def _two_salaried(client: TestClient, root: Path) -> tuple[dict, str]:
    payload = body([applicant("Meera Joshi", "salaried", pan=PAN_A),
                    applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B, aadhaar_last4="4321")])
    return create(client, payload, root)


def test_a_document_satisfies_only_the_item_of_the_applicant_whose_pan_it_carries(client: TestClient,
                                                                                   published_data_root: Path):
    headers, case_id = _two_salaried(client, published_data_root)
    doc = add_doc(published_data_root, case_id, "salary_slip", {"pan": PAN_B})
    found = items(checklist(client, headers, case_id))
    assert found["lap_salary_slips:a2"]["status"] == "satisfied"
    assert found["lap_salary_slips:a2"]["document_ids"] == [doc]
    assert found["lap_salary_slips:a1"]["status"] == "missing"


@pytest.mark.parametrize("fields", [{"aadhaar_number": "XXXX XXXX 4321"}, {"person_name": "ANIL JOSHI"}],
                         ids=["aadhaar", "name"])
def test_without_a_pan_aadhaar_then_the_name_attribute_the_document(client: TestClient, published_data_root: Path,
                                                                    fields: dict):
    headers, case_id = _two_salaried(client, published_data_root)
    add_doc(published_data_root, case_id, "form_16", fields)
    found = items(checklist(client, headers, case_id))
    assert (found["lap_form_16:a2"]["status"], found["lap_form_16:a1"]["status"]) == ("satisfied", "missing")


def test_a_document_matching_no_applicant_waits_for_a_person_and_counts_for_no_one(client: TestClient,
                                                                                    published_data_root: Path):
    headers, case_id = _two_salaried(client, published_data_root)
    add_doc(published_data_root, case_id, "form_16", {"pan": PAN_B})
    stray = add_doc(published_data_root, case_id, "form_16", {"person_name": "Someone Else"})
    found = items(checklist(client, headers, case_id))
    meera, anil = found["lap_form_16:a1"], found["lap_form_16:a2"]
    assert meera["status"] == "in_review" and meera["document_ids"] == [stray]
    assert meera["deficiency"] == "1 document not yet attributed to an applicant"
    assert anil["status"] == "satisfied" and stray not in anil["document_ids"]


def test_with_one_applicant_asked_for_an_item_a_document_matching_no_one_counts_for_them(client: TestClient,
                                                                                         published_data_root: Path):
    payload = body([applicant("Meera Joshi", "senp", pan=PAN_A), applicant("Anil Joshi", "salaried", "co_applicant",
                                                                          pan=PAN_B)])
    headers, case_id = create(client, payload, published_data_root)
    add_doc(published_data_root, case_id, "salary_slip", {})
    elsewhere = add_doc(published_data_root, case_id, "salary_certificate", {"pan": PAN_A})
    found = items(checklist(client, headers, case_id))
    assert found["lap_salary_slips:a2"]["status"] == "satisfied"
    assert found["lap_salary_certificate:a2"]["status"] == "missing", "Meera's PAN: not Anil's document"
    assert elsewhere not in found["lap_salary_certificate:a2"]["document_ids"]


def test_a_bank_statement_matching_no_one_is_not_assumed_to_be_either_applicants(client: TestClient,
                                                                                 published_data_root: Path):
    # Each applicant has one bank-statement item (business accounts; salary account), so per item it
    # looks like one holder; but the statement could be either person's, so it waits for a person.
    payload = body([applicant("Meera Joshi", "senp", pan=PAN_A), applicant("Anil Joshi", "salaried", "co_applicant",
                                                                          pan=PAN_B)])
    headers, case_id = create(client, payload, published_data_root)
    stray = add_doc(published_data_root, case_id, "bank_statement", {})
    found = items(checklist(client, headers, case_id))
    for item_id in ("lap_business_bank_statements:a1", "lap_salary_account_statements:a2"):
        assert found[item_id]["status"] == "in_review", item_id
        assert found[item_id]["document_ids"] == [stray]
        assert found[item_id]["deficiency"] == "1 document not yet attributed to an applicant"


def test_any_one_of_the_documents_an_item_names_satisfies_it(client: TestClient, published_data_root: Path):
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried", pan=PAN_A)]), published_data_root)
    add_doc(published_data_root, case_id, "passport", {"pan": PAN_A})
    add_doc(published_data_root, case_id, "sale_deed", {})
    found = items(checklist(client, headers, case_id))
    assert found["lap_identity_proof:a1"]["status"] == "satisfied"
    assert found["lap_address_proof:a1"]["status"] == "satisfied", "a passport is also an address proof"
    assert found["lap_title_deed:p1"]["status"] == "satisfied"


# --- The gate counts the login stage only (L-06.4) ---


def _waive(root: Path, case_id: str, item_ids: list[str]) -> None:
    conn = db.connect(root)
    try:
        conn.executemany(
            "INSERT INTO checklist_waivers (case_id, item_id, reason, decided_by, decided_at) VALUES (?, ?, ?, ?, ?)",
            [(case_id, i, "Held on file", "ananya-krishnan", "2026-09-29T10:00:00Z") for i in item_ids])
        conn.commit()
    finally:
        conn.close()


def test_the_review_gate_counts_only_the_login_stage(client: TestClient, published_data_root: Path):
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")], case_type="balance_transfer"),
                              published_data_root)
    r = checklist(client, headers, case_id)
    login = [i for i in r["items"] if i["stage"] == "login"]
    later = [i for i in r["items"] if i["stage"] != "login"]
    assert later and any(i["blocking"] is False for i in later)
    assert r["blocking_open"] == sum(1 for i in login if i["blocking"])
    assert r["gate_pct"] == 85 and r["score_pct"] == 0.0
    _waive(published_data_root, case_id, [i["item_id"] for i in login])
    r = checklist(client, headers, case_id)
    assert {i["status"] for i in r["items"] if i["stage"] != "login"} == {"missing"}
    assert (r["score_pct"], r["blocking_open"], r["gate_met"], r["ready_for_credit"]) == (100.0, 0, True, True)


def test_the_score_is_the_satisfied_weight_of_the_login_items(client: TestClient, published_data_root: Path):
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")]), published_data_root)
    r = checklist(client, headers, case_id)
    login = {i["item_id"]: i["weight"] for i in r["items"] if i["stage"] == "login"}
    _waive(published_data_root, case_id, ["lap_salary_slips:a1"])
    expected = round(100 * login["lap_salary_slips:a1"] / sum(login.values()), 1)
    assert checklist(client, headers, case_id)["score_pct"] == expected


def _derive(applicants: list[LapApplicant], lap=None):
    lap = lap or writer.load_authored_sections()["checklist_taxonomy"].lap
    detail = LapCaseDetail(case_id="LAP-2026-000001", loan={}, applicants=applicants, properties=[])
    return derive(lap, load_lap_config(), "fresh", detail)


def _person(key: str, seq: int, name: str, profile: str, role: str = "applicant") -> LapApplicant:
    return LapApplicant(key=key, seq=seq, name=name, role=role, profile=profile, role_label=role.title(),
                        values={"name": name, "role": role, "profile": profile})


def test_a_blocking_item_of_a_later_stage_does_not_block_credit_review():
    lap = writer.load_authored_sections()["checklist_taxonomy"].lap
    items = [i.model_copy(update={"blocking": True}) if i.id == "lap_salary_certificate" else i for i in lap.items]
    derived = _derive([_person("a1", 1, "Anil Joshi", "salaried")], lap.model_copy(update={"items": items}))
    by_id = {i.item.id: i.item for i in derived.instances}
    assert by_id["lap_salary_certificate:a1"].blocking is False
    assert by_id["lap_salary_slips:a1"].blocking is True


def test_two_applicants_of_the_same_name_keep_their_own_groups():
    derived = _derive([_person("a1", 1, "Anil Joshi", "salaried"),
                       _person("a2", 2, "Anil Joshi", "senp", "co_applicant")])
    assert derived.groups[:2] == ["Anil Joshi · Applicant", "Anil Joshi · Co-applicant"]
    twins = _derive([_person("a1", 1, "Anil Joshi", "salaried"), _person("a2", 2, "Anil Joshi", "senp")])
    assert twins.groups[:2] == ["Anil Joshi · Applicant", "Anil Joshi · Applicant (2)"]
    assert len({i.item.id for i in twins.instances}) == len(twins.instances)


# --- The query list and every reader of the checklist ---


def test_the_query_list_asks_for_the_lap_documents_naming_the_applicant(client: TestClient):
    payload = body([applicant("Meera Joshi", "senp", gstin="27ABCDE1234F1Z5"),
                    applicant("Anil Joshi", "salaried", "co_applicant")])
    headers, case_id = create(client, payload)
    needed = [q["text"] for q in client.get(f"/api/cases/{case_id}/queries", headers=headers).json()
              if q["group"] == "documents_needed"]
    assert "Salary slips of Anil Joshi for the latest three months." in needed
    assert any(t.startswith("Income tax returns of Meera Joshi with computation of income for AY ") for t in needed)
    assert "Registered sale or conveyance deed of Property 1 (Pune 411038)." in needed
    assert not any("Entity PAN" in t or "Audited financial statements" in t for t in needed), "no BBG request"


def test_every_reader_of_the_checklist_works_on_a_lap_case(client: TestClient, published_data_root: Path):
    from engine import cam

    payload = body([applicant("Meera Joshi", "senp", pan=PAN_A, gstin="27ABCDE1234F1Z5"),
                    applicant("Anil Joshi", "salaried", "co_applicant")], case_type="bt_top_up")
    headers, case_id = create(client, payload, published_data_root)
    add_doc(published_data_root, case_id, "bank_statement", {"pan": PAN_A})
    analyst = sign_in(client, ANALYST)
    for path in ("/checklist", "/queries", "/progress"):
        assert client.get(f"/api/cases/{case_id}{path}", headers=analyst).status_code == 200, path
    conn = db.connect(published_data_root)
    try:
        case = cases.get_case(conn, case_id)
        assert queries.build(conn, published_data_root, case_id)
        inputs = policy.gather(conn, published_data_root, case)
        assert inputs.values["blocking_items_open"].value > 0
        policy.assess(conn, published_data_root, case)
        assert reads.readiness(conn, published_data_root, case).groups
        snap = recalculation.snapshot(conn, published_data_root, case_id)
        assert snap is not None and snap.figures == {} and snap.period is None, "no business-banking figure"
        assert snap.norms and all(n.startswith("L") for n in snap.norms), "the LAP norms, not business banking's"
        memo = cam.build(conn, published_data_root, case)
        assert memo is not None
        assert applicable_items(published_data_root, case, None) == ([], False), "no business-banking item"
    finally:
        conn.close()


def test_the_checklist_follows_a_change_to_the_applicant_rows(client: TestClient, published_data_root: Path):
    """L-06.7: re-derived from the stored rows every time, so a changed profile changes the items."""
    headers, case_id = create(client, body([applicant("Anil Joshi", "salaried")]))
    assert "lap_salary_slips:a1" in items(checklist(client, headers, case_id))
    conn = db.connect(published_data_root)
    try:
        conn.execute("UPDATE lap_applicants SET profile = 'senp' WHERE case_id = ? AND key = 'a1'", (case_id,))
        conn.commit()
    finally:
        conn.close()
    r = checklist(client, headers, case_id)
    assert "lap_itr:a1" in items(r) and "lap_salary_slips:a1" in absent(r)
    assert absent(r)["lap_salary_slips:a1"]["reason"] == "Anil Joshi is self-employed non-professional"


def test_a_lap_case_without_its_form_has_an_empty_provisional_checklist(client: TestClient, published_data_root: Path):
    conn = db.connect(published_data_root)
    try:
        conn.execute(
            """INSERT INTO cases (id, borrower, constitution, facilities, amount_inr, channel, stage, as_of,
                   created_by, created_at, product) VALUES ('LAP-2026-000099', 'No Form', 'unknown', '[]', 1, 'other',
                   'Intake', '2026-09-29', 'arjun-deshpande', '2026-09-29T00:00:00', 'lap')""")
        conn.commit()
    finally:
        conn.close()
    r = checklist(client, sign_in(client, RM), "LAP-2026-000099")
    assert (r["items"], r["provisional"], r["groups"]) == ([], True, [])


def test_the_lap_record_carries_the_role_and_profile_labels(client: TestClient):
    payload = body([applicant("Meera Joshi", "senp"), applicant("Ravi Joshi", None, "guarantor")])
    headers, case_id = create(client, payload)
    main, other = client.get(f"/api/lap/cases/{case_id}", headers=headers).json()["applicants"]
    assert (main["role_label"], main["profile_label"]) == ("Applicant", "Self-employed non-professional")
    assert (other["role_label"], other["profile_label"]) == ("Guarantor", None)


# --- Business banking is not affected ---


def test_a_business_banking_case_reads_as_before_beside_a_lap_case(client: TestClient):
    rm = sign_in(client, RM)
    create(client, body([applicant("Anil Joshi", "salaried")]))
    bbg = client.post("/api/cases", json=new_case(), headers=rm).json()
    r = checklist(client, rm, bbg["id"])
    assert r["groups"] == [] and r["not_applicable"] == []
    assert {(i["stage"], i["request"]) for i in r["items"]} == {(None, None)}
    assert not any(i["item_id"].startswith("lap_") for i in r["items"])
    sections = set(reader.load_checklist_taxonomy(_root(client)).sections)
    assert {i["section"] for i in r["items"]} <= sections


# --- The configuration ---


def _root(client: TestClient) -> Path:
    import os

    return Path(os.environ["CREDITIQ_DATA_ROOT"])


def _sections():
    return writer.load_authored_sections()


def _lap_problems(sections: dict) -> list[str]:
    return [p for p in cross_check(sections, writer.load_ingestion_sections(), facilities=option_ids("facilities"))
            if "lap" in p]


def _with_item(sections: dict, **change) -> dict:
    taxonomy = sections["checklist_taxonomy"]
    lap = taxonomy.lap
    first = lap.items[0].model_copy(update=change)
    lap = lap.model_copy(update={"items": [first, *lap.items[1:]]})
    return {**sections, "checklist_taxonomy": taxonomy.model_copy(update={"lap": lap})}


def test_the_shipped_lap_checklist_validates():
    assert _lap_problems(_sections()) == []


def test_a_document_type_no_one_publishes_is_refused():
    problems = _lap_problems(_with_item(_sections(), satisfied_by=["lap_application_from"]))
    assert problems == ["checklist_taxonomy.lap.items.lap_application_form: satisfied_by unknown document type "
                        "'lap_application_from'"]


def test_an_unknown_stage_or_section_is_refused():
    problems = _lap_problems(_with_item(_sections(), stage="sanction", section="Paperwork"))
    assert len(problems) == 2 and "unknown stage 'sanction'" in problems[0] and "'Paperwork'" in problems[1]


def test_a_pending_type_once_published_must_leave_the_pending_list():
    sections = _sections()
    taxonomy = sections["checklist_taxonomy"]
    pending = [*taxonomy.lap.pending_document_types, LapPendingType(id="bank_statement", name="Bank statement")]
    lap = taxonomy.lap.model_copy(update={"pending_document_types": pending})
    problems = _lap_problems({**sections, "checklist_taxonomy": taxonomy.model_copy(update={"lap": lap})})
    assert problems == ["checklist_taxonomy.lap.pending_document_types: 'bank_statement' is a published document "
                        "type; remove it here"]


@pytest.mark.parametrize(("change", "message"), [
    ({"scope": "case", "applies_to": {"profiles": ["salaried"]}}, "a case item cannot test profiles"),
    ({"scope": "property", "request": "Deed of {applicant}"}, "request may name only ['property']"),
    ({"applies_to": {"profile": ["salaried"]}}, "Extra inputs are not permitted"),
    ({"coverage": {"kind": "parties"}}, "needs the case's parties"),
])
def test_an_item_that_does_not_hold_together_is_refused(change: dict, message: str):
    raw = {"id": "lap_x", "name": "X", "section": "KYC", "scope": "applicant", "stage": "login",
           "satisfied_by": ["salary_slip"], "blocking": True, "weight": 1, "why": "w", "basis": "b",
           "request": "X of {applicant}", "source": "provisional", **change}
    with pytest.raises(ValueError, match=message.replace("[", r"\[").replace("]", r"\]")):
        LapItemDef.model_validate(raw)


def test_every_value_an_item_tests_is_a_choice_of_the_lap_form():
    config = load_lap_config()
    lap = writer.load_authored_sections()["checklist_taxonomy"].lap
    lists = {"case_types": "case_types", "profiles": "profiles", "roles": "roles", "other_income": "other_income",
             "property_types": "property_types"}
    for item in lap.items:
        for key, options in lists.items():
            assert set(getattr(item.applies_to, key) or []) <= config.option_ids(options), (item.id, key)
        assert set(item.applies_to.has or []) <= set(config.checklist.fields), item.id


def test_a_document_naming_someone_who_is_not_an_applicant_never_counts_for_one(client: TestClient,
                                                                                published_data_root: Path):
    # The only applicant could own any KYC document, but this one names another person: it never
    # counts for the applicant, and waits for a person (its party flag asks whose it is).
    headers, case_id = create(client, body([applicant("Test Person", "non_earning")]), published_data_root)
    add_doc(published_data_root, case_id, "director_kyc", {"pan": "ZZZPZ9999Z", "person_name": "Someone Else"})
    found = items(checklist(client, headers, case_id))
    for item in ("lap_pan_individual:a1", "lap_identity_proof:a1"):
        assert found[item]["status"] == "in_review", "waits for a person; never satisfied by another's document"
        assert found[item]["deficiency"] == "1 document not yet attributed to an applicant"

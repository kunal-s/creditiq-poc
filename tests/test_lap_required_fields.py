"""Loan against property: the bare minimum each applicant and each property must show before the case goes to
credit review (config/lap_required_fields.yaml, engine/lap/required_fields.py; LAP FRD L-11, L-12, L-07.5).

As business banking's required fields (tests/test_pending_fields.py): a field is missing only when a document that
should supply it is on file, attributed to that applicant or property, and the value was not read; the gate shuts
with the blocker `required_fields`, the query list asks for it, and a person may still send the case on with a
reason. Documents are filed straight into the store (tests/triangulation.py). Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine import db
from engine.lap.config import load_lap_config
from engine.lap.required_fields import RequiredFieldsError, load_required_fields, parse
from tests import lap_support
from tests.conftest import ANALYST, sign_in
from tests.test_lap_checklist import AS_OF, PAN_A, PAN_B, applicant, create
from tests.triangulation import add_doc

PAN_CHECK = "Applicant's PAN agrees across their documents"
OWNERS_CHECK = "Owners on the title document are on the application"
DEED = {"property_description": "Flat 402, Wing C, Sunrise Towers, Kothrud, Pune 411038",
        "buyer_names": ["Meera Joshi"]}


def _body(applicants: list[dict], properties: list[dict] | None = None) -> dict:
    places = properties if properties is not None else [{"city": "Pune", "pin": "411038"}]
    return {
        "loan": lap_support.loan({"case_type": "fresh", "loan_amount_inr": 8_500_000}),
        "applicants": [{"key": f"a{n}", "values": lap_support.applicant(v)} for n, v in enumerate(applicants, start=1)],
        "properties": [{"key": f"p{n}", "values": lap_support.prop(v)} for n, v in enumerate(places, start=1)],
    }


MEERA_AND_ANIL = [applicant("Meera Joshi", "salaried", pan=PAN_A),
                  applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B)]


def _case(client: TestClient, root: Path, applicants: list[dict] | None = None,
          properties: list[dict] | None = None) -> str:
    return create(client, _body(applicants or MEERA_AND_ANIL, properties), root)[1]


def _doc(root: Path, case_id: str, type_id: str, fields: dict, identity: dict | None = None) -> str:
    """A document as read, with the identity the reading gave it (the names and numbers it is attributed by)."""
    doc_id = add_doc(root, case_id, type_id, fields)
    if identity is not None:
        conn = db.connect(root)
        try:
            conn.execute("UPDATE documents SET identity = ? WHERE id = ?", (json.dumps(identity), doc_id))
            conn.commit()
        finally:
            conn.close()
    return doc_id


def _gate(client: TestClient, case_id: str) -> dict:
    response = client.get(f"/api/cases/{case_id}/progress", headers=sign_in(client, ANALYST))
    assert response.status_code == 200, response.text
    return response.json()["gate"]


def _gaps(client: TestClient, case_id: str) -> dict[str, dict]:
    return {g["field"]: g for g in _gate(client, case_id)["required_fields"]}


def _queries(client: TestClient, case_id: str) -> list[dict]:
    response = client.get(f"/api/cases/{case_id}/queries", headers=sign_in(client, ANALYST))
    assert response.status_code == 200, response.text
    found = response.json()
    return found.get("items") if isinstance(found, dict) else found


def _waive_login_items(client: TestClient, root: Path, case_id: str) -> None:
    """Every login requirement waived, so only the required fields can hold the gate."""
    checklist = client.get(f"/api/cases/{case_id}/checklist", headers=sign_in(client, ANALYST)).json()
    conn = db.connect(root)
    try:
        conn.executemany(
            "INSERT INTO checklist_waivers (case_id, item_id, reason, decided_by, decided_at) VALUES (?, ?, ?, ?, ?)",
            [(case_id, i["item_id"], "Held on file", "ananya-krishnan", "2026-09-29T10:00:00Z")
             for i in checklist["items"] if i["stage"] == "login"])
        conn.commit()
    finally:
        conn.close()


def _everything_read(root: Path, case_id: str) -> None:
    _doc(root, case_id, "pan_card", {"pan": PAN_A, "name": "Meera Joshi", "date_of_birth": "12/04/1984"},
         {"pan": PAN_A, "name": "Meera Joshi"})
    _doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "1234", "name": "Anil Joshi", "date_of_birth": "1981"},
         {"name": "Anil Joshi"})
    _doc(root, case_id, "consumer_bureau_report", {"pan": PAN_B, "name": "Anil Joshi", "date_of_birth": "03/02/1981"},
         {"pan": PAN_B, "name": "Anil Joshi"})
    _doc(root, case_id, "property_title", DEED)


# --- A field read empty is named for its applicant or property ---


def test_a_pan_card_read_without_its_pan_names_that_applicant(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _doc(root, case_id, "pan_card", {"name": "Meera Joshi", "date_of_birth": "12/04/1984"}, {"name": "Meera Joshi"})
    gate = _gate(client, case_id)
    assert "required_fields" in gate["blockers"] and gate["can_open"] is False
    assert gate["required_fields"] == [{"field": "pan:a1", "label": "Meera Joshi: PAN", "stops": [PAN_CHECK]}]
    asked = [q for q in _queries(client, case_id) if q["source_kind"] == "required_field"]
    assert [q["text"] for q in asked] == [
        f'The documents received do not show the PAN of Meera Joshi; the check "{PAN_CHECK}" waits for it. '
        "Please provide it."]
    assert asked[0]["group"] == "clarifications" and asked[0]["source_ref"] == "pan:a1"


def test_a_pan_card_read_without_the_date_of_birth_names_that_applicant(client: TestClient,
                                                                         published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    # Attributed to Anil by his PAN; nothing else of his shows a date of birth.
    _doc(root, case_id, "pan_card", {"pan": PAN_B, "name": "Anil Joshi"}, {"pan": PAN_B, "name": "Anil Joshi"})
    assert _gaps(client, case_id) == {"date_of_birth:a2": {"field": "date_of_birth:a2",
                                                           "label": "Anil Joshi: date of birth", "stops": []}}
    # Another of his documents that shows it is enough.
    _doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "5678", "name": "Anil Joshi", "date_of_birth": "1981"},
         {"name": "Anil Joshi"})
    assert _gaps(client, case_id) == {}


def test_a_title_deed_without_its_owners_names_that_property(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _doc(root, case_id, "property_title", {"property_description": DEED["property_description"]})
    gate = _gate(client, case_id)
    assert "required_fields" in gate["blockers"]
    assert gate["required_fields"] == [{"field": "owners:p1", "label": "Property 1 (Pune 411038): owners",
                                        "stops": [OWNERS_CHECK]}]
    texts = [q["text"] for q in _queries(client, case_id) if q["source_kind"] == "required_field"]
    assert texts == [f'The documents received do not show the owners of Property 1 (Pune 411038); the check '
                     f'"{OWNERS_CHECK}" waits for it. Please provide it.']


def test_with_two_properties_a_document_counts_for_the_one_its_owners_or_its_pin_name(client: TestClient,
                                                                                      published_data_root: Path):
    root = published_data_root
    places = [{"city": "Pune", "pin": "411038", "owners": ["a1"]}, {"city": "Nashik", "pin": "422005", "owners": ["a2"]}]
    case_id = _case(client, root, properties=places)
    # Anil owns Property 2: his deed without its description is Property 2's gap, not Property 1's.
    _doc(root, case_id, "property_title", {"buyer_names": ["Anil Joshi"]})
    assert set(_gaps(client, case_id)) == {"address:p2"}
    # A tax receipt with no owner read is told apart by the PIN code of its address: it shows Property 2's.
    _doc(root, case_id, "property_tax_receipt", {"property_address": "Shop 3, College Road, Nashik 422005"})
    assert _gaps(client, case_id) == {}
    # A valuation and a deed that show no owner are Property 1's, by its PIN code: its owners are not shown.
    _doc(root, case_id, "valuation_report", {"property_address": "Flat 402, Kothrud, Pune 411038"})
    _doc(root, case_id, "property_title", {"seller_names": ["A Seller"], "property_description": "Kothrud, 411038"})
    assert set(_gaps(client, case_id)) == {"owners:p1"}
    assert _gaps(client, case_id)["owners:p1"]["label"] == "Property 1 (Pune 411038): owners"


# --- What does not make a gap ---


def test_a_document_not_received_makes_no_gap(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    gate = _gate(client, case_id)
    assert gate["required_fields"] == [] and "required_fields" not in gate["blockers"]
    # A document of a type that supplies none of them asks for none of them either.
    _doc(root, case_id, "bank_statement", {"account_holder_name": "Meera Joshi"}, {"name": "Meera Joshi"})
    assert _gaps(client, case_id) == {}
    assert not [q for q in _queries(client, case_id) if q["source_kind"] == "required_field"]


def test_a_document_that_waits_for_a_person_counts_for_no_applicant(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    # Names no one and could be either applicant's: whose it is waits for a person (its party flag), not this list.
    _doc(root, case_id, "pan_card", {"father_name": "Someone"})
    assert _gaps(client, case_id) == {}


def test_form_60_declared_removes_the_pan_requirement(client: TestClient, published_data_root: Path):
    root = published_data_root
    bureau = {"name": "Meera Joshi", "date_of_birth": "12/04/1984"}
    with_pan = _case(client, root, [applicant("Meera Joshi", "salaried", pan=PAN_A)])
    _doc(root, with_pan, "consumer_bureau_report", bureau, {"name": "Meera Joshi"})
    assert set(_gaps(client, with_pan)) == {"pan:a1"}
    form60 = _case(client, root, [applicant("Meera Joshi", "salaried", form60=True)])
    _doc(root, form60, "consumer_bureau_report", bureau, {"name": "Meera Joshi"})
    assert _gaps(client, form60) == {}


# --- The gate opens when everything is read, and may be passed with a reason ---


def test_everything_read_opens_the_gate(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _waive_login_items(client, root, case_id)
    _everything_read(root, case_id)
    gate = _gate(client, case_id)
    assert (gate["required_fields"], gate["blockers"], gate["can_open"]) == ([], [], True)
    made = client.post(f"/api/cases/{case_id}/assessment", headers=sign_in(client, ANALYST))
    assert made.status_code == 200, made.text


def test_a_field_any_one_of_its_documents_shows_is_not_missing(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _waive_login_items(client, root, case_id)
    _everything_read(root, case_id)
    _doc(root, case_id, "income_tax_return", {"pan": PAN_A}, {"pan": PAN_A})          # Meera's: no name read
    _doc(root, case_id, "property_tax_receipt", {"assessee_name": "Meera Joshi"})    # no address, but the deed has it
    _doc(root, case_id, "aadhaar_masked", {"aadhaar_last4": "9012", "name": "Anil Joshi"}, {"name": "Anil Joshi"})
    gate = _gate(client, case_id)
    assert (gate["blockers"], gate["required_fields"]) == ([], [])


def test_a_gap_shuts_the_gate_and_the_case_goes_on_only_with_a_reason(client: TestClient, published_data_root: Path):
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    later = _case(client, root)
    _waive_login_items(client, root, later)
    _doc(root, later, "pan_card", {"pan": PAN_A, "name": "Meera Joshi"}, {"pan": PAN_A, "name": "Meera Joshi"})
    gate = _gate(client, later)
    assert gate["blockers"] == ["required_fields"]
    assert [g["label"] for g in gate["required_fields"]] == ["Meera Joshi: date of birth"]
    refused = client.post(f"/api/cases/{later}/assessment", headers=analyst)
    assert refused.status_code == 409 and refused.json()["detail"]["blockers"] == ["required_fields"]
    made = client.post(f"/api/cases/{later}/assessment", headers=analyst,
                       json={"reason": "Date of birth to follow with the Aadhaar; credit to proceed."})
    assert made.status_code == 200, made.text
    after = _gate(client, later)
    assert after["open"] and after["opened_anyway"].startswith("Date of birth to follow")
    assert [g["label"] for g in after["required_fields"]] == ["Meera Joshi: date of birth"]   # still listed
    conn = db.connect(root)
    try:
        logged = conn.execute("SELECT detail FROM decision_log WHERE case_id = ? AND action = 'case.created_anyway'",
                              (later,)).fetchone()
    finally:
        conn.close()
    assert json.loads(logged["detail"])["required_fields"] == ["Meera Joshi: date of birth"]


def _refresh(root: Path, case_id: str) -> dict[str, int]:
    """The query list refreshed, as the engine does after each change; each required-field item's state."""
    from engine import queries

    conn = db.connect(root)
    try:
        queries.refresh(conn, root, case_id)
        return {r["source_ref"]: r["resolved"] for r in conn.execute(
            "SELECT source_ref, resolved FROM query_items WHERE case_id = ? AND source_kind = 'required_field'",
            (case_id,))}
    finally:
        conn.close()


def test_a_gap_met_later_is_resolved_and_one_taken_off_is_no_longer_needed(client: TestClient,
                                                                           published_data_root: Path):
    from engine.queries import NO_LONGER_NEEDED, RESOLVED

    root = published_data_root
    case_id = _case(client, root)
    _doc(root, case_id, "pan_card", {"name": "Meera Joshi"}, {"name": "Meera Joshi"})
    assert _refresh(root, case_id) == {"pan:a1": 0, "date_of_birth:a1": 0}
    _doc(root, case_id, "aadhaar_masked", {"name": "Meera Joshi", "date_of_birth": "1984"}, {"name": "Meera Joshi"})
    assert _refresh(root, case_id) == {"pan:a1": 0, "date_of_birth:a1": RESOLVED}
    # Form 60 declared in place of the PAN: the PAN is no longer asked of her.
    conn = db.connect(root)
    try:
        conn.execute("""UPDATE lap_applicants SET "values" = json_set("values", '$.form60', json('true'))
                        WHERE case_id = ? AND key = 'a1'""", (case_id,))
        conn.commit()
    finally:
        conn.close()
    assert _refresh(root, case_id) == {"pan:a1": NO_LONGER_NEEDED, "date_of_birth:a1": RESOLVED}


# --- The configuration is checked when first read ---


def _raw() -> dict:
    import yaml

    from engine.lap.required_fields import PATH

    return yaml.safe_load(PATH.read_text(encoding="utf-8"))


def _types() -> dict:
    import yaml

    from engine.lap.required_fields import FIELDS

    return yaml.safe_load(FIELDS.read_text(encoding="utf-8"))["types"]


def test_the_published_list_holds_together():
    config = load_required_fields()
    assert [r.id for r in config.applicant] == ["name", "pan", "date_of_birth"]
    assert [r.id for r in config.property] == ["owners", "address"]
    assert next(r for r in config.applicant if r.id == "pan").unless == "form60"


@pytest.mark.parametrize(("change", "problem"), [
    (lambda raw: raw["applicant"][0]["from"].append("pan_card.middle_name"), "'middle_name' is not a field of pan_card"),
    (lambda raw: raw["applicant"][0]["from"].append("ration_card.name"), "'ration_card' is not a document type"),
    (lambda raw: raw["applicant"][1].update(unless="name"), "unless 'name' is not a checkbox"),
    (lambda raw: raw["property"][0].update(stops=["ID-01"]), "stops 'ID-01' is not a rule"),
    (lambda raw: raw["wording"].update(query="{field} {when}"), "wording.query may use only"),
    (lambda raw: raw["applicant"][2].update(match="owners"), "only a property requirement"),
])
def test_a_list_that_does_not_hold_together_is_refused(change, problem):
    raw = _raw()
    change(raw)
    with pytest.raises(RequiredFieldsError, match=problem):
        parse(raw, _types(), {"XL-01", "XL-13", "XL-15", "XL-20"}, load_lap_config())


def test_business_banking_reads_its_own_required_fields_unchanged(client: TestClient, published_data_root: Path):
    """The LAP list is not business banking's: a business banking case's gate asks only for config/ingestion/fields.yaml
    `required_fields` (tests/test_pending_fields.py holds that list's behaviour)."""
    from tests.conftest import make_case

    root = published_data_root
    case_id = make_case(client, sign_in(client, ANALYST), root, assessment_open=False)
    _doc(root, case_id, "pan_card", {"name": "Meera Joshi"}, {"name": "Meera Joshi"})
    assert not any(":" in g["field"] for g in _gate(client, case_id)["required_fields"])

"""Loan against property: a case created from its own form, beside business banking
(docs/lap-functional-requirements.md L-01.2, L-02.3; test plan TC-L09, TC-L10).

The form's own checks are in tests/test_lap_intake.py; here, what the engine does with a form it accepts:
its own case numbers, the duplicate check across both products, what it stores and logs, who may read it,
and that a business-banking case is not affected."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine.contracts import CaseSummary

from engine import db
from tests import lap_support
from tests.conftest import ANALYST, MANAGER, RM, new_case, sign_in

PAN_MAIN = "ABCDE1234F"
PAN_CO = "PQRST6789K"
SUMMARY_KEYS = set(CaseSummary.model_fields)
# A person's PAN (fourth letter P): the one a proprietorship banks under, so a business banking case
# can carry it as its own (engine/intake_rules.py checks the holder letter).
PAN_PERSON = "PQRPT6789K"


def lap_body(loan: dict | None = None, applicants: list[dict] | None = None, properties: list[dict] | None = None,
             **extra) -> dict:
    """The minimum the form needs (TC-L03), with any value replaced or added."""
    rows = applicants if applicants is not None else [{"name": "Meera Joshi", "profile": "senp"}]
    places = properties if properties is not None else [{"city": "Pune"}]
    return {
        "loan": lap_support.loan({"case_type": "fresh", "loan_amount_inr": 8_500_000, **(loan or {})}),
        "applicants": [{"key": f"a{n}", "values": lap_support.applicant(v)} for n, v in enumerate(rows, start=1)],
        "properties": [{"key": f"p{n}", "values": lap_support.prop(v)} for n, v in enumerate(places, start=1)],
        **extra,
    }


def full_body() -> dict:
    return lap_body(
        loan={"case_type": "bt_top_up", "loan_amount_inr": 8_500_000, "bt_amount_inr": 4_000_000,
              "topup_amount_inr": 4_500_000, "existing_lender": "Another Bank", "tenor_months": 180,
              "end_use": "business_expansion", "application_id": "LA0012345", "customer_id": "C-9001"},
        applicants=[
            {"name": "Meera Joshi", "profile": "senp", "pan": PAN_MAIN, "aadhaar_last4": "4321",
             "gstin": "27ABCDE1234F1Z5", "udyam": "UDYAM-MH-26-0012345", "other_income": ["rental"]},
            {"name": "Anil Joshi", "role": "co_applicant", "profile": "salaried", "pan": PAN_CO,
             "relationship": "spouse"},
        ],
        properties=[{"city": "Pune", "pin": "411038", "property_type": "residential_flat",
                     "occupancy": "self_occupied_residence", "declared_value_inr": 15_000_000,
                     "owners": ["a1", "a2"]}],
    )


def create(client: TestClient, headers: dict, body: dict) -> dict:
    response = client.post("/api/lap/cases", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _rows(root: Path, sql: str, *args) -> list:
    conn = db.connect(root)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


# --- The form ---


def test_the_form_comes_with_its_lists_and_the_users_branch(client: TestClient):
    form = client.get("/api/lap/form", headers=sign_in(client, RM))
    assert form.status_code == 200, form.text
    form = form.json()
    assert [s["id"] for s in form["sections"]] == ["loan", "applicants", "properties"]
    assert form["branch_default"] == "mumbai_hub"
    named = {f["options"] for s in form["sections"] for f in s["fields"] if f["options"]}
    assert named <= set(form["options"]) and "branches" in named
    assert [o["id"] for o in form["options"]["branches"]] == ["mumbai_hub", "head_office"]


def test_the_form_and_creation_need_case_create(client: TestClient):
    assert client.get("/api/lap/form").status_code == 401
    manager = sign_in(client, MANAGER)
    assert client.get("/api/lap/form", headers=manager).status_code == 403
    assert client.post("/api/lap/cases", json=lap_body(), headers=manager).status_code == 403


# --- TC-L10: case numbers ---


def test_lap_numbers_run_on_their_own_and_bbg_numbers_are_unaffected(client: TestClient, published_data_root):
    rm = sign_in(client, RM)
    first = create(client, rm, lap_body())
    year = first["created_at"][:4]
    bbg_first = client.post("/api/cases", json=new_case(), headers=rm).json()
    second = create(client, rm, lap_body(applicants=[{"name": "Second Applicant", "profile": "salaried"}]))
    bbg_second = client.post("/api/cases", json=new_case(borrower="Second Borrower"), headers=rm).json()
    assert [first["id"], second["id"]] == [f"LAP-{year}-000001", f"LAP-{year}-000002"]
    assert [bbg_first["id"], bbg_second["id"]] == [f"BBG-{year}-000001", f"BBG-{year}-000002"]
    assert [tuple(r) for r in _rows(published_data_root, "SELECT year, last FROM case_seq")] == [(int(year), 2)]


def test_a_lap_number_already_taken_is_skipped_and_none_is_reused(client: TestClient, published_data_root):
    rm = sign_in(client, RM)
    first = create(client, rm, lap_body())
    year = first["created_at"][:4]
    conn = db.connect(published_data_root)
    try:
        conn.execute(
            """INSERT INTO cases (id, borrower, constitution, facilities, amount_inr, channel, stage, as_of,
                   created_by, created_at, product) VALUES (?, 'Older Case', 'unknown', '[]', 1, 'other', 'Intake',
                   '2026-01-01', 'arjun-deshpande', '2026-01-01T00:00:00', 'lap')""", (f"LAP-{year}-000002",))
    finally:
        conn.close()
    assert create(client, rm, lap_body(applicants=[{"name": "Third", "profile": "sep"}]))["id"] == f"LAP-{year}-000003"
    deleted = client.request("DELETE", f"/api/cases/{first['id']}", json={"reason": "test data"}, headers=rm)
    assert deleted.status_code == 204, deleted.text
    assert create(client, rm, lap_body(applicants=[{"name": "Fourth", "profile": "sep"}]))["id"] == f"LAP-{year}-000004"


# --- What a case created from the form carries ---


def test_the_case_carries_the_main_applicant_and_the_loan(client: TestClient):
    case = create(client, sign_in(client, RM), full_body())
    assert (case["product"], case["case_type"], case["borrower"], case["amount_inr"]) == (
        "lap", "bt_top_up", "Meera Joshi", 8_500_000)
    assert (case["pan"], case["gstin"], case["udyam"], case["cin"]) == (
        PAN_MAIN, "27ABCDE1234F1Z5", "UDYAM-MH-26-0012345", None)
    assert case["constitution"] == "unknown" and case["facilities"] == []
    assert (case["channel"], case["bank_stage"], case["branch"]) == ("other", "login", "mumbai_hub")
    assert case["stage"] == "Intake" and case["application_id"] == "LA0012345" and case["customer_id"] == "C-9001"
    assert case["as_of"] == case["created_at"][:10]
    assert case["header"]["loan_amount_inr"] == {"value": "8500000", "proposed": None, "source": "person"}
    assert case["header"]["end_use"]["value"] == "business_expansion"
    assert "branch" not in case["header"]


def test_a_non_individual_applicant_gives_the_case_its_constitution_and_a_chosen_branch(client: TestClient):
    body = lap_body(loan={"branch": "head_office"},
                    applicants=[{"name": "Joshi Traders LLP", "profile": "non_individual", "constitution": "llp"}])
    case = create(client, sign_in(client, RM), body)
    assert case["constitution"] == "llp" and case["branch"] == "head_office"
    assert case["header"]["branch"] == {"value": "head_office", "proposed": None, "source": "person"}


def test_the_lap_case_reads_back_as_the_form_sent_it(client: TestClient):
    rm = sign_in(client, RM)
    case = create(client, rm, full_body())
    lap = client.get(f"/api/lap/cases/{case['id']}", headers=rm)
    assert lap.status_code == 200, lap.text
    lap = lap.json()
    assert lap["case_id"] == case["id"]
    assert lap["loan"]["tenor_months"] == 180 and lap["loan"]["bt_amount_inr"] == 4_000_000
    main, co = lap["applicants"]
    assert (main["key"], main["seq"], main["name"], main["role"], main["profile"]) == (
        "a1", 1, "Meera Joshi", "applicant", "senp")
    assert main["values"]["aadhaar_last4"] == "4321" and main["values"]["other_income"] == ["rental"]
    assert (co["seq"], co["role"], co["profile"], co["values"]["relationship"]) == (2, "co_applicant", "salaried",
                                                                                     "spouse")
    assert lap["properties"] == [{"key": "p1", "seq": 1, "values": {
        "city": "Pune", "pin": "411038", "property_type": "residential_flat", "occupancy": "self_occupied_residence",
        "declared_value_inr": 15_000_000, "owners": ["a1", "a2"]}}]


def test_the_case_is_listed_with_the_others(client: TestClient):
    rm = sign_in(client, RM)
    case = create(client, rm, lap_body())
    listed = next(c for c in client.get("/api/cases", headers=rm).json() if c["id"] == case["id"])
    assert (listed["product"], listed["case_type"], listed["borrower"]) == ("lap", "fresh", "Meera Joshi")


def test_a_refused_form_names_what_is_missing_and_what_is_refused(client: TestClient):
    body = lap_body(loan={"case_type": "takeover"}, applicants=[{"profile": "senp"}], properties=[{}])
    response = client.post("/api/lap/cases", json=body, headers=sign_in(client, RM))
    assert response.status_code == 422
    detail = response.json()["detail"]
    # Coded as business banking codes its refusals (engine/contracts/intake.py IntakeRefusal).
    assert set(detail) == {"code", "message", "missing", "invalid"}
    assert detail["code"] == "minimum_missing"
    assert detail["missing"] == ["applicants[0].name", "properties[0].city_or_pin"]
    assert detail["invalid"] == [{"field": "loan.case_type", "reason": "is not one of the choices"}]
    assert not _rows_for_any_case(client)


def _rows_for_any_case(client: TestClient) -> list:
    return client.get("/api/cases", headers=sign_in(client, ANALYST)).json()


# --- TC-L09: duplicates ---


def _conflict(client: TestClient, headers: dict, body: dict) -> dict:
    response = client.post("/api/lap/cases", json=body, headers=headers)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert set(detail) == {"message", "duplicates"}
    assert all(set(d) == SUMMARY_KEYS for d in detail["duplicates"])
    return detail


def test_a_co_applicant_pan_on_a_business_banking_case_is_a_duplicate(client: TestClient):
    rm = sign_in(client, RM)
    bbg = client.post("/api/cases", json=new_case(pan=PAN_PERSON, constitution="proprietorship"), headers=rm).json()
    detail = _conflict(client, rm, full_body() | {"applicants": [
        {"key": "a1", "values": {"name": "Meera Joshi", "profile": "senp", "form60": True}},
        {"key": "a2", "values": {"name": "Anil Joshi", "role": "co_applicant", "pan": PAN_PERSON.lower()}}]})
    assert [d["id"] for d in detail["duplicates"]] == [bbg["id"]]


def test_an_applicant_pan_on_another_lap_case_is_a_duplicate(client: TestClient):
    rm = sign_in(client, RM)
    first = create(client, rm, full_body())
    again = lap_body(applicants=[{"name": "Someone Else", "profile": "salaried", "pan": PAN_CO}])
    assert [d["id"] for d in _conflict(client, rm, again)["duplicates"]] == [first["id"]]


def test_an_application_id_already_used_is_a_duplicate(client: TestClient):
    rm = sign_in(client, RM)
    bbg = client.post("/api/cases", json=new_case(application_id="LA0012345"), headers=rm).json()
    detail = _conflict(client, rm, lap_body(loan={"application_id": "la0012345"}))
    assert [d["id"] for d in detail["duplicates"]] == [bbg["id"]]


def test_creating_anyway_records_the_reason_and_never_a_pan_or_aadhaar(client: TestClient, published_data_root):
    rm = sign_in(client, RM)
    first = create(client, rm, full_body())
    assert client.post("/api/lap/cases", json=full_body() | {"duplicate_override_reason": "  "},
                       headers=rm).status_code == 409
    second = create(client, rm, full_body() | {"duplicate_override_reason": "Second property of the same family"})
    (row,) = _rows(published_data_root, "SELECT actor, detail FROM decision_log WHERE case_id = ? "
                   "AND action = 'case.created'", second["id"])
    detail = json.loads(row["detail"])
    assert row["actor"] == "arjun-deshpande"
    assert detail["product"] == "lap" and detail["case_type"] == "bt_top_up"
    assert detail["duplicates"] == [first["id"]]
    assert detail["duplicate_override_reason"] == "Second property of the same family"
    assert detail["config_version"]
    for secret in (PAN_MAIN, PAN_CO, "4321"):
        assert secret not in row["detail"]


def test_a_business_banking_case_still_finds_a_lap_main_applicant_pan(client: TestClient):
    rm = sign_in(client, RM)
    lap = create(client, rm, lap_body(applicants=[{"name": "Meera Joshi", "profile": "senp", "pan": PAN_PERSON}]))
    response = client.post("/api/cases", json=new_case(pan=PAN_PERSON, constitution="proprietorship"), headers=rm)
    assert response.status_code == 409 and lap["id"] in response.text


# --- Business banking stays as it was ---


def test_business_banking_create_refuses_the_lap_product(client: TestClient):
    response = client.post("/api/cases", json=new_case(product="lap"), headers=sign_in(client, RM))
    assert response.status_code == 422
    assert "own form" in response.json()["detail"]


def test_meta_lists_lap_with_its_form_and_its_case_types(client: TestClient):
    meta = client.get("/api/meta", headers=sign_in(client, RM)).json()
    assert [(p["id"], p["label"], p["form"], p["tabs"]) for p in meta["products"]] == [
        ("bbg", "Business banking", None, None),
        ("lap", "Loan against property", "lap",
         ["overview", "identity", "documents", "extraction", "completeness", "verifications", "crossVerification",
          "policy", "outputs", "rating", "submission", "comparison"]),
    ]
    assert meta["product_default"] == "bbg"
    assert [o["id"] for o in meta["product_case_types"]["lap"]] == ["fresh", "balance_transfer", "top_up",
                                                                    "bt_top_up"]
    bbg = next(p for p in meta["products"] if p["id"] == "bbg")
    assert {"new", "renewal", "enhancement", "takeover", "unknown"} == {o["id"] for o in bbg["case_types"]}


# --- Reading, refreshing and deleting ---


def test_a_lap_case_is_read_only_by_who_may_see_it(client: TestClient):
    rm, analyst = sign_in(client, RM), sign_in(client, ANALYST)
    theirs = create(client, analyst, lap_body())
    assert client.get(f"/api/lap/cases/{theirs['id']}", headers=rm).status_code == 404
    assert client.get(f"/api/lap/cases/{theirs['id']}", headers=analyst).status_code == 200
    mine = create(client, rm, lap_body(applicants=[{"name": "Own Applicant", "profile": "sep"}]))
    assert client.get(f"/api/lap/cases/{mine['id']}", headers=analyst).status_code == 200


def test_a_business_banking_case_has_no_lap_record(client: TestClient):
    rm = sign_in(client, RM)
    bbg = client.post("/api/cases", json=new_case(), headers=rm).json()
    assert client.get(f"/api/lap/cases/{bbg['id']}", headers=rm).status_code == 404
    assert client.get("/api/lap/cases/LAP-2000-000001", headers=rm).status_code == 404


NON_INDIVIDUAL = lap_body(applicants=[{"name": "Joshi Traders LLP", "profile": "non_individual",
                                        "constitution": "llp"}])


@pytest.mark.parametrize("body", [full_body(), NON_INDIVIDUAL], ids=["individual", "llp"])
def test_the_case_workspace_reads_a_lap_case(client: TestClient, published_data_root, body):
    """A LAP case's constitution (llp here) need not be one of business banking's; nothing breaks on it."""
    from engine import pipeline

    analyst = sign_in(client, ANALYST)
    case = create(client, analyst, body)
    conn = db.connect(published_data_root)
    try:
        pipeline.refresh_case(conn, published_data_root, case["id"])
    finally:
        conn.close()
    for path in ("", "/progress", "/checklist", "/files", "/documents", "/queries", "/parties"):
        assert client.get(f"/api/cases/{case['id']}{path}", headers=analyst).status_code == 200, path


@pytest.mark.parametrize("who", [RM, ANALYST])
def test_deleting_a_lap_case_removes_its_lap_rows(client: TestClient, published_data_root, who):
    headers = sign_in(client, who)
    case = create(client, headers, full_body())
    other = create(client, headers, lap_body(applicants=[{"name": "Kept", "profile": "sep"}]))
    deleted = client.request("DELETE", f"/api/cases/{case['id']}", json={"reason": "test data"}, headers=headers)
    assert deleted.status_code == 204, deleted.text
    for table in ("lap_cases", "lap_applicants", "lap_properties"):
        assert not _rows(published_data_root, f"SELECT 1 FROM {table} WHERE case_id = ?", case["id"]), table
        assert _rows(published_data_root, f"SELECT 1 FROM {table} WHERE case_id = ?", other["id"]), table
    assert client.get(f"/api/lap/cases/{case['id']}", headers=headers).status_code == 404

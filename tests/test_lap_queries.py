"""Loan against property: the query list and the checks behind it (docs/lap-functional-requirements.md
L-03.8, L-08, L-14.3). A case's cross-checks run by product (config/crosschecks.yaml `products`), the
parties documents are attributed to are its applicants, an item that dropped out because it no longer
applies is "no longer needed" and not "resolved", and the customer is asked only for the checklist
stages the case's bank stage has reached (config/app.yaml `lap_request_stages`). Business banking's
list is held as it was. Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, crosschecks, db, parties, pipeline, queries
from engine.configstore import reader
from tests.conftest import RM, make_case, sign_in
from tests.test_lap_checklist import PAN_A, PAN_B, applicant, body, create
from tests.triangulation import add_doc

# A loan against property case runs its own checks (engine/lap/crosschecks/), none of business banking's.
LAP_RULES = {f"XL-{n:02d}" for n in range(1, 25)}
IDENTIFIER_RULES = {"ID-01", "ID-02", "ID-05"}
BBG_ONLY = {"BA-01", "BA-02", "TO-03"}
LOGIN_ONLY = {"lap_title_deed", "lap_property_tax", "lap_application_form"}
LATER = {"lap_title_chain", "lap_occupancy_certificate", "lap_approved_plan"}


def _two_applicants(client: TestClient, root: Path) -> tuple[dict, str]:
    payload = body([applicant("Meera Joshi", "salaried", pan=PAN_A, aadhaar_last4="1234"),
                    applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B, aadhaar_last4="4321")])
    return create(client, payload, root)


def _listed(client: TestClient, headers: dict, case_id: str) -> list[dict]:
    response = client.get(f"/api/cases/{case_id}/queries", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _db(root: Path, sql: str, *args) -> list:
    conn = db.connect(root)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _write(root: Path, sql: str, *args) -> None:
    conn = db.connect(root)
    try:
        conn.execute(sql, args)
    finally:
        conn.close()


def _refresh(root: Path, case_id: str) -> None:
    conn = db.connect(root)
    try:
        pipeline.refresh_case(conn, root, case_id)
    finally:
        conn.close()


def _fail(root: Path, case_id: str, rule_id: str, query: str, area: str = "accounts") -> str:
    """A stored finding that failed, as a run before the rule stopped running for the product left it."""
    finding_id = f"FND-{rule_id}-{case_id}"
    _write(root, """INSERT INTO findings (id, case_id, rule_id, title, outcome, severity, blocking, explanation, sides,
                    query, area) VALUES (?, ?, ?, ?, 'fail', 'moderate', 0, 'x', '[]', ?, ?)""",
           finding_id, case_id, rule_id, rule_id, query, area)
    return finding_id


# --- Cross-checks by product ---


def test_the_published_rules_split_by_product(published_data_root: Path):
    checks = reader.load_crosschecks(published_data_root)
    assert {r.id for r in checks.rules_for("lap")} == LAP_RULES
    assert BBG_ONLY | IDENTIFIER_RULES <= {r.id for r in checks.rules_for("bbg")}
    assert {r.id for r in checks.rules_for(None)} == {r.id for r in checks.rules_for("bbg")}


def test_a_lap_case_runs_none_of_the_business_banking_rules(client: TestClient, published_data_root: Path):
    _, case_id = _two_applicants(client, published_data_root)
    conn = db.connect(published_data_root)
    try:
        crosschecks.run(conn, published_data_root, cases.get_case(conn, case_id))
        ran = {r["rule_id"] for r in conn.execute("SELECT rule_id FROM findings WHERE case_id = ?", (case_id,))}
    finally:
        conn.close()
    assert ran <= LAP_RULES and not ran & (BBG_ONLY | IDENTIFIER_RULES)


def test_no_business_banking_clarification_is_asked_of_a_lap_case(client: TestClient, published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    for rule in sorted(BBG_ONLY):
        _fail(published_data_root, case_id, rule, f"Please explain {rule}.")
    _fail(published_data_root, case_id, "ID-01", "Please confirm the PAN.", "identity")
    found = _listed(client, headers, case_id)
    asked = {q["source_ref"].split(":")[0] for q in found if q["source_kind"] == "finding" and not q["resolved"]}
    assert asked == set(), "a stored finding of a rule that does not run for LAP asks nothing"


def test_a_finding_that_was_asked_is_no_longer_needed_once_its_rule_stops_running(client: TestClient,
                                                                                     published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    stale = _fail(published_data_root, case_id, "TO-03", "Please explain the turnover.", "turnover")
    _write(published_data_root, """INSERT INTO query_items (id, case_id, grp, text, source_kind, source_ref, evidence,
            resolved) VALUES ('Q-OLD', ?, 'clarifications', 'Please explain the turnover.', 'finding', ?, '[]', 0)""",
           case_id, f"TO-03:{stale}")
    old = next(q for q in _listed(client, headers, case_id) if q["id"] == "Q-OLD")
    assert (old["resolved"], old["no_longer_needed"]) == (True, True)


# --- Parties from the applicants ---


def test_the_parties_of_a_lap_case_are_its_applicants(client: TestClient, published_data_root: Path):
    _, case_id = _two_applicants(client, published_data_root)
    conn = db.connect(published_data_root)
    try:
        parties.refresh(conn, published_data_root, case_id)
        listed = parties.list_parties(conn, case_id)
    finally:
        conn.close()
    assert [(p.name, p.role, p.pan) for p in listed] == [("Meera Joshi", "applicant", PAN_A),
                                                         ("Anil Joshi", "co_applicant", PAN_B)]


def _party_of(root: Path, doc_id: str) -> tuple[str | None, str | None]:
    row = _db(root, "SELECT party_id, party_flag FROM documents WHERE id = ?", doc_id)[0]
    return row["party_id"], row["party_flag"]


def _applicant_id(root: Path, case_id: str, name: str) -> str:
    return next(r["id"] for r in _db(root, "SELECT id, name FROM parties WHERE case_id = ?", case_id)
                if r["name"] == name)


def test_a_document_is_attributed_to_the_applicant_by_pan_then_aadhaar_then_name(client: TestClient,
                                                                                    published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    by_pan = add_doc(published_data_root, case_id, "director_kyc", {"pan": PAN_B, "person_name": "A. Joshi"})
    by_aadhaar = add_doc(published_data_root, case_id, "director_kyc", {"aadhaar_number": "XXXX XXXX 1234"})
    by_name = add_doc(published_data_root, case_id, "director_kyc", {"person_name": "ANIL JOSHI"})
    _refresh(published_data_root, case_id)
    anil, meera = (_applicant_id(published_data_root, case_id, n) for n in ("Anil Joshi", "Meera Joshi"))
    assert _party_of(published_data_root, by_pan) == (anil, None)
    assert _party_of(published_data_root, by_aadhaar) == (meera, None)
    assert _party_of(published_data_root, by_name) == (anil, None)
    assert not [q for q in _listed(client, headers, case_id) if q["source_kind"] == "party"]


def test_a_document_matching_no_applicant_is_flagged_on_the_query_list(client: TestClient,
                                                                        published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    stray = add_doc(published_data_root, case_id, "director_kyc", {"pan": "ZZZZZ9999Z", "person_name": "Someone Else"})
    _refresh(published_data_root, case_id)
    assert _party_of(published_data_root, stray) == (None, "no_party")
    flagged = [q for q in _listed(client, headers, case_id) if q["source_kind"] == "party" and not q["resolved"]]
    assert len(flagged) == 1 and "does not match anyone on this application" in flagged[0]["text"]


def test_the_documents_of_one_file_matching_no_applicant_give_one_line(client: TestClient,
                                                                        published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    first = add_doc(published_data_root, case_id, "director_kyc", {"pan": "ZZZZZ9999Z", "person_name": "Someone Else"})
    second = add_doc(published_data_root, case_id, "director_kyc", {"pan": "YYYYY8888Y", "person_name": "Another One"})
    file_id = _db(published_data_root, "SELECT file_id FROM documents WHERE id = ?", first)[0]["file_id"]
    _write(published_data_root, "UPDATE documents SET file_id = ? WHERE id = ?", file_id, second)
    _refresh(published_data_root, case_id)
    flagged = [q for q in _listed(client, headers, case_id) if q["source_kind"] == "party"]
    assert len(flagged) == 1 and not flagged[0]["resolved"], "one open line for the file, none closed"
    assert {e["document_id"] for e in flagged[0]["evidence"]} == {first, second}


def test_a_flag_against_the_old_party_list_clears_when_the_document_matches_an_applicant(
        client: TestClient, published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    doc = add_doc(published_data_root, case_id, "director_kyc", {"pan": PAN_A})
    _write(published_data_root, """INSERT INTO review_items (id, case_id, kind, ref, summary, status, detail, created_at)
            VALUES ('RV-OLD', ?, 'party', ?, 'x', 'open', ?, '2026-09-29T00:00:00Z')""", case_id, f"party:{doc}",
           json.dumps({"document_id": doc, "flag": "no_party"}))
    _refresh(published_data_root, case_id)
    assert not [q for q in _listed(client, headers, case_id) if q["source_kind"] == "party" and not q["resolved"]]


# --- "No longer needed" and "resolved" ---


def test_an_item_that_no_longer_applies_is_no_longer_needed_and_one_that_was_met_is_resolved(
        client: TestClient, published_data_root: Path):
    headers, case_id = _two_applicants(client, published_data_root)
    before = {q["source_ref"]: q for q in _listed(client, headers, case_id)}
    assert not before["lap_salary_slips:a1"]["resolved"]
    # Met: a salary slip with the applicant's PAN.
    add_doc(published_data_root, case_id, "salary_slip", {"pan": PAN_A})
    # A request made for the business banking checklist before the case moved to its own.
    _write(published_data_root, """INSERT INTO query_items (id, case_id, grp, text, source_kind, source_ref, evidence,
            resolved) VALUES ('Q-BBG', ?, 'documents_needed', 'PAN card of the borrowing entity.', 'checklist',
            'pan_entity', '[]', 1)""", case_id)
    after = {q["source_ref"]: q for q in _listed(client, headers, case_id)}
    met = after["lap_salary_slips:a1"]
    assert (met["resolved"], met["no_longer_needed"]) == (True, False)
    gone = after["pan_entity"]
    assert (gone["resolved"], gone["no_longer_needed"]) == (True, True)
    assert not after["lap_salary_slips:a2"]["resolved"] and not after["lap_salary_slips:a2"]["no_longer_needed"]


def test_an_item_not_asked_for_at_the_stage_any_more_is_no_longer_needed(client: TestClient,
                                                                          published_data_root: Path):
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried", pan=PAN_A)]), published_data_root)
    _write(published_data_root, "UPDATE cases SET bank_stage = 'pd' WHERE id = ?", case_id)
    assert LATER <= {q["source_ref"].split(":")[0] for q in _listed(client, headers, case_id) if not q["resolved"]}
    _write(published_data_root, "UPDATE cases SET bank_stage = 'login' WHERE id = ?", case_id)
    back = {q["source_ref"].split(":")[0]: q for q in _listed(client, headers, case_id)}
    assert all(back[i]["no_longer_needed"] for i in LATER)


# --- The query list by stage ---


def test_only_login_items_are_asked_of_the_customer_at_login(client: TestClient, published_data_root: Path):
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried", pan=PAN_A)]), published_data_root)
    asked = {q["source_ref"].split(":")[0] for q in _listed(client, headers, case_id)
             if q["group"] == "documents_needed" and not q["resolved"]}
    assert LOGIN_ONLY <= asked
    assert not LATER & asked, "later stages stay on the checklist, unasked"
    listed = {i["item_id"].split(":")[0]: i for i in
              client.get(f"/api/cases/{case_id}/checklist", headers=headers).json()["items"]}
    assert all(listed[i]["status"] == "missing" and listed[i]["stage"] != "login" for i in LATER)


def test_later_stage_items_are_asked_once_the_case_reaches_that_stage(client: TestClient, published_data_root: Path):
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried", pan=PAN_A)]), published_data_root)
    _write(published_data_root, "UPDATE cases SET bank_stage = 'pd' WHERE id = ?", case_id)
    asked = {q["source_ref"].split(":")[0] for q in _listed(client, headers, case_id) if not q["resolved"]}
    assert LATER <= asked
    assert "lap_society_noc" not in asked, "a pre-disbursal item is not yet asked at the personal discussion"


def test_the_stages_asked_for_come_from_configuration(monkeypatch):
    monkeypatch.setattr(queries, "load_app_config", lambda: {"lap_request_stages": {"login": ["login", "x"]},
                                                              "bank_stages": {"default": "login"}})
    assert queries.requested_stages("login") == {"login", "x"} and queries.requested_stages(None) == {"login", "x"}
    assert queries.requested_stages("sanction") is None, "a bank stage not listed asks for every stage"


# --- Business banking is as it was ---


def test_a_business_banking_case_keeps_its_clarifications_and_resolves_what_it_resolves(
        client: TestClient, published_data_root: Path):
    headers = sign_in(client, RM)
    case_id = make_case(client, headers, published_data_root)
    for rule in sorted(BBG_ONLY):
        _fail(published_data_root, case_id, rule, f"Please explain {rule}.")
    _write(published_data_root, """INSERT INTO query_items (id, case_id, grp, text, source_kind, source_ref, evidence,
            resolved) VALUES ('Q-GONE', ?, 'documents_needed', 'Gone.', 'checklist', 'pan_entity_gone', '[]', 0)""",
           case_id)
    found = _listed(client, headers, case_id)
    asked = {q["source_ref"].split(":")[0] for q in found if q["source_kind"] == "finding" and not q["resolved"]}
    assert asked == BBG_ONLY
    gone = next(q for q in found if q["id"] == "Q-GONE")
    assert (gone["resolved"], gone["no_longer_needed"]) == (True, False)
    assert not any(q["no_longer_needed"] for q in found)


# --- The new loan against property checks reach the query list ---


def test_failed_lap_checks_are_on_the_query_list_with_their_own_wording(client: TestClient, published_data_root: Path):
    root = published_data_root
    payload = body([applicant("Meera Joshi", "senp", pan=PAN_A, monthly_income_inr=100_000)])
    headers, case_id = create(client, payload, root)
    add_doc(root, case_id, "income_tax_return", {"pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000})
    add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Sunil Kondapalli"})
    _refresh(root, case_id)
    asked = {q["source_ref"].split(":")[0]: q["text"] for q in _listed(client, headers, case_id)
             if q["source_kind"] == "finding" and not q["resolved"]}
    assert "Meera Joshi" in asked["XL-23"] and "declared income" in asked["XL-23"]
    assert "Sunil Kondapalli" in asked["XL-14"]

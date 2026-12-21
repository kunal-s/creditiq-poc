"""Loan against property: the legal, technical and RCU verifications of a case (docs/lap-functional-requirements.md
L-15; config/lap_verifications.yaml): proposed per property and by the loan amount's band, idempotently; following
the case as properties come and go and the amount changes; each change checked, with a reason, and kept in the
decision log with its values before and after. A business banking case has none. Every name is fictional."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import db
from engine.lap import verification_config
from engine.lap.verification_config import VerificationConfigError, parse
from tests.conftest import ANALYST, MANAGER, RM, new_case, sign_in
from tests.test_lap_checklist import PAN_A, applicant, body, create
from tests.triangulation import add_doc

REASON = "Vendor confirmed the visit"
ONE_CRORE = 10_000_000
ADMIN = "nikhil.sawant@rblbank.com"


def _root() -> Path:
    return Path(os.environ["CREDITIQ_DATA_ROOT"])


def _case(client: TestClient, amount: int = 8_500_000, places: int = 1) -> tuple[dict, str]:
    payload = body([applicant("Meera Joshi", "senp", pan=PAN_A)],
                   [{"city": city, "pin": pin} for city, pin in [("Pune", "411038"), ("Nashik", "422001")][:places]])
    payload["loan"]["loan_amount_inr"] = amount
    return create(client, payload)


def _list(client: TestClient, headers: dict, case_id: str) -> dict:
    response = client.get(f"/api/lap/cases/{case_id}/verifications", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


FIRST_KINDS = ("legal", "technical", "rcu")
"""The kinds the first verifications had: the property's, and the appraisal's. The field (FI) kinds are tested apart."""


def _shape(view: dict, kinds: tuple[str, ...] = FIRST_KINDS) -> list[tuple[str, str, int, bool]]:
    return [(t["kind"], t["scope"], t["slot"], t["needed"]) for t in view["tasks"] if t["kind"] in kinds]


def _task(view: dict, kind: str, scope: str, slot: int = 1) -> dict:
    return next(t for t in view["tasks"] if (t["kind"], t["scope"], t["slot"]) == (kind, scope, slot))


def _patch(client: TestClient, headers: dict, case_id: str, task_id: str, payload: dict):
    return client.patch(f"/api/lap/cases/{case_id}/verifications/{task_id}", json=payload, headers=headers)


def _log(case_id: str, action: str) -> list[dict]:
    conn = db.connect(_root())
    try:
        rows = conn.execute("SELECT * FROM decision_log WHERE case_id = ? AND action = ? ORDER BY rowid",
                            (case_id, action)).fetchall()
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
    finally:
        conn.close()


def _sql(sql: str, params: tuple) -> None:
    conn = db.connect(_root())
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


# --- Proposed from configuration ---


def test_each_property_gets_a_legal_and_one_valuer_up_to_one_crore_and_the_case_one_rcu(client: TestClient):
    headers, case_id = _case(client, amount=8_500_000, places=2)
    view = _list(client, headers, case_id)
    assert _shape(view) == [("legal", "p1", 1, True), ("technical", "p1", 1, True),
                            ("legal", "p2", 1, True), ("technical", "p2", 1, True), ("rcu", "case", 1, True)]
    assert {t["status"] for t in view["tasks"]} == {"proposed"}
    assert _task(view, "legal", "p1")["scope_label"] == "Property 1 · Pune 411038"
    assert _task(view, "rcu", "case")["scope_label"] is None
    assert [s["id"] for s in view["statuses"]] == ["proposed", "initiated", "report_received", "read", "reviewed"]
    assert [o["id"] for o in view["outcomes"]] == ["positive", "negative", "refer", "clear", "clear_with_conditions",
                                                  "not_clear"]
    assert {k["id"]: k["outcomes"] for k in view["kinds"]}["legal"] == ["clear", "clear_with_conditions", "not_clear"]
    assert view["review_outcomes"] == ["negative", "refer", "not_clear"]
    assert view["outcome_from"] == "report_received"
    assert {k["id"]: k["label"] for k in view["kinds"]}["rcu"] == "lap.verifications.kind.rcu"


def test_above_one_crore_each_property_gets_two_valuers(client: TestClient):
    headers, case_id = _case(client, amount=15_000_000)
    assert _shape(_list(client, headers, case_id)) == [
        ("legal", "p1", 1, True), ("technical", "p1", 1, True), ("technical", "p1", 2, True), ("rcu", "case", 1, True)]


def test_the_valuer_bands_take_one_crore_itself_in_the_first():
    config = verification_config.load_verification_config()
    assert [config.valuers.count_for(a) for a in (1, ONE_CRORE, ONE_CRORE + 1, None)] == [1, 1, 2, 1]
    assert config.valuers.status == "provisional"


def test_proposing_is_idempotent(client: TestClient):
    headers, case_id = _case(client, places=2)
    first = _list(client, headers, case_id)
    second = _list(client, headers, case_id)
    assert [t["id"] for t in first["tasks"]] == [t["id"] for t in second["tasks"]]
    conn = db.connect(_root())
    try:
        assert conn.execute("SELECT COUNT(*) FROM lap_verifications WHERE case_id = ?", (case_id,)).fetchone()[0] == 7
    finally:
        conn.close()
    proposed = _log(case_id, "lap.verifications.proposed")
    assert len(proposed) == 1 and proposed[0]["actor"] == "system" and len(proposed[0]["detail"]["added"]) == 7


# --- The tasks follow the case ---


def test_a_property_added_later_gets_its_tasks_and_a_removed_one_keeps_them_no_longer_needed(client: TestClient):
    headers, case_id = _case(client)
    _list(client, headers, case_id)
    _sql('INSERT INTO lap_properties (case_id, key, seq, "values") VALUES (?, ?, ?, ?)',
         (case_id, "p2", 2, json.dumps({"city": "Nashik", "pin": "422001", "property_type": "plot", "owners": ["a1"]})))
    view = _list(client, headers, case_id)
    assert ("legal", "p2", 1, True) in _shape(view) and ("technical", "p2", 1, True) in _shape(view)
    legal_p2 = _task(view, "legal", "p2")
    assert _patch(client, headers, case_id, legal_p2["id"], {"status": "initiated", "vendor": "Kale Associates",
                                                              "reason": REASON}).status_code == 200

    _sql("DELETE FROM lap_properties WHERE case_id = ? AND key = ?", (case_id, "p2"))
    view = _list(client, headers, case_id)
    kept = _task(view, "legal", "p2")
    assert kept["id"] == legal_p2["id"] and kept["needed"] is False and kept["not_needed"] == "property_removed"
    assert (kept["status"], kept["vendor"], kept["scope_label"]) == ("initiated", "Kale Associates",
                                                                     "Property 2 · Nashik 422001")
    assert [t["scope"] for t in view["tasks"]] == ["p1", "p1", "a1", "a1", "p2", "p2", "case"]
    assert _log(case_id, "lap.verifications.proposed")[-1]["detail"]["no_longer_needed"] == [
        legal_p2["id"], _task(view, "technical", "p2")["id"]]


def test_the_valuers_follow_the_loan_amount(client: TestClient):
    headers, case_id = _case(client, amount=8_500_000)
    _list(client, headers, case_id)
    loan = client.get(f"/api/lap/cases/{case_id}", headers=headers).json()["loan"]
    raised = client.put(f"/api/lap/cases/{case_id}/loan", headers=headers,
                        json={"loan": {**loan, "loan_amount_inr": 12_000_000}, "reason": "Customer asked for more"})
    assert raised.status_code == 200, raised.text
    second = _task(_list(client, headers, case_id), "technical", "p1", 2)
    assert second["needed"] is True
    lowered = client.put(f"/api/lap/cases/{case_id}/loan", headers=headers,
                         json={"loan": {**loan, "loan_amount_inr": 9_000_000}, "reason": "Customer asked for less"})
    assert lowered.status_code == 200, lowered.text
    kept = _task(_list(client, headers, case_id), "technical", "p1", 2)
    assert (kept["id"], kept["needed"], kept["not_needed"]) == (second["id"], False, "not_proposed")


# --- Changes, with a reason, in the decision log ---


def test_a_change_is_kept_with_who_when_why_and_each_value_before_and_after(client: TestClient):
    headers, case_id = _case(client)
    task = _task(_list(client, headers, case_id), "technical", "p1")
    analyst = sign_in(client, ANALYST)
    response = _patch(client, analyst, case_id, task["id"], {
        "status": "initiated", "vendor": "  Deshmukh Valuers  ", "date_initiated": "2026-11-28", "reason": REASON})
    assert response.status_code == 200, response.text
    changed = _task(response.json(), "technical", "p1")
    assert (changed["status"], changed["vendor"], changed["date_initiated"]) == ("initiated", "Deshmukh Valuers",
                                                                                 "2026-11-28")
    assert (changed["changed_by"], changed["changed_by_name"]) == ("ananya-krishnan", "Ananya Krishnan")
    assert changed["changed_at"] and changed["remarks"] is None
    [entry] = _log(case_id, "lap.verification.changed")
    assert entry["actor"] == "ananya-krishnan" and entry["at"] == changed["changed_at"]
    assert entry["detail"] == {
        "reason": REASON, "task_id": task["id"], "kind": "technical", "scope": "p1", "slot": 1,
        "changed": {"status": {"before": "proposed", "after": "initiated"},
                    "vendor": {"before": None, "after": "Deshmukh Valuers"},
                    "date_initiated": {"before": None, "after": "2026-11-28"}},
    }


def test_an_outcome_is_recorded_once_the_report_is_received_with_its_document(client: TestClient):
    headers, case_id = _case(client)
    task = _task(_list(client, headers, case_id), "legal", "p1")
    document = add_doc(_root(), case_id, "title_search_report", {})
    response = _patch(client, headers, case_id, task["id"], {
        "status": "report_received", "date_initiated": "2026-11-20", "date_report_received": "2026-11-27",
        "outcome": "not_clear", "remarks": "Chain of title has a gap in 2009.", "document_id": document,
        "reason": "Report received from the advocate"})
    assert response.status_code == 200, response.text
    got = _task(response.json(), "legal", "p1")
    assert (got["outcome"], got["document_id"], got["date_report_received"]) == ("not_clear", document, "2026-11-27")
    assert document in {d["id"] for d in response.json()["documents"]}
    cleared = _patch(client, headers, case_id, task["id"], {"remarks": "  ", "reason": "Remarks moved to the CAM"})
    assert cleared.status_code == 200 and _task(cleared.json(), "legal", "p1")["remarks"] is None
    assert _log(case_id, "lap.verification.changed")[-1]["detail"]["changed"] == {
        "remarks": {"before": "Chain of title has a gap in 2009.", "after": None}}


# --- Refusals ---


@pytest.mark.parametrize("payload", [
    {"status": "initiated"},
    {"status": "initiated", "reason": ""},
    {"status": "initiated", "reason": " ok "},
])
def test_a_change_without_a_reason_of_three_characters_is_refused(client: TestClient, payload: dict):
    headers, case_id = _case(client)
    task = _task(_list(client, headers, case_id), "rcu", "case")
    assert _patch(client, headers, case_id, task["id"], payload).status_code == 422
    assert _log(case_id, "lap.verification.changed") == []


@pytest.mark.parametrize("payload, status", [
    ({"status": "waiting"}, 422),
    ({"status": None}, 422),
    ({"status": "report_received", "outcome": "excellent"}, 422),
    ({"outcome": "positive"}, 422),
    ({"outcome": "clear"}, 409),
    ({"status": "initiated", "outcome": "not_clear"}, 409),
    ({"date_initiated": "2026-11-30", "date_report_received": "2026-11-29"}, 422),
    ({"date_initiated": "30/11/2026"}, 422),
    ({"document_id": "D-NOT-ON-THIS-CASE"}, 422),
    ({"vendor": "Kale Associates", "colour": "blue"}, 422),
    ({}, 422),
])
def test_a_value_the_configuration_does_not_allow_is_refused_and_nothing_changes(client: TestClient, payload: dict,
                                                                                  status: int):
    headers, case_id = _case(client)
    task = _task(_list(client, headers, case_id), "legal", "p1")
    response = _patch(client, headers, case_id, task["id"], {**payload, "reason": REASON})
    assert response.status_code == status, response.text
    assert _task(_list(client, headers, case_id), "legal", "p1") == task
    assert _log(case_id, "lap.verification.changed") == []


def test_an_outcome_cannot_stay_when_the_status_goes_back_before_the_report(client: TestClient):
    headers, case_id = _case(client)
    task = _task(_list(client, headers, case_id), "legal", "p1")
    done = _patch(client, headers, case_id, task["id"],
                  {"status": "read", "outcome": "not_clear", "reason": REASON})
    assert done.status_code == 200, done.text
    assert _patch(client, headers, case_id, task["id"], {"status": "initiated", "reason": REASON}).status_code == 409
    back = _patch(client, headers, case_id, task["id"], {"status": "initiated", "outcome": None, "reason": REASON})
    assert back.status_code == 200 and _task(back.json(), "legal", "p1")["outcome"] is None


def test_an_unknown_task_is_404(client: TestClient):
    headers, case_id = _case(client)
    _list(client, headers, case_id)
    assert _patch(client, headers, case_id, "VT-NOT-A-TASK", {"status": "initiated", "reason": REASON}).status_code == 404


def test_reading_needs_sight_of_the_case_and_changing_needs_the_permission_to_create_cases(client: TestClient):
    headers, case_id = _case(client)
    task = _task(_list(client, headers, case_id), "legal", "p1")
    manager = sign_in(client, MANAGER)
    assert client.get(f"/api/lap/cases/{case_id}/verifications", headers=manager).status_code == 200
    assert _patch(client, manager, case_id, task["id"], {"status": "initiated", "reason": REASON}).status_code == 403
    assert client.get(f"/api/lap/cases/{case_id}/verifications", headers=sign_in(client, ADMIN)).status_code == 403
    assert client.get(f"/api/lap/cases/{case_id}/verifications").status_code == 401
    # An RM sees only the cases they created; the case is not disclosed to anyone else without sight of it.
    other = client.post("/api/cases", json=new_case(), headers=sign_in(client, ANALYST))
    assert client.get(f"/api/lap/cases/{other.json()['id']}/verifications", headers=headers).status_code == 404


def test_a_business_banking_case_has_no_verifications(client: TestClient):
    headers = sign_in(client, RM)
    created = client.post("/api/cases", json=new_case(), headers=headers)
    assert created.status_code == 201, created.text
    case_id = created.json()["id"]
    assert client.get(f"/api/lap/cases/{case_id}/verifications", headers=headers).status_code == 404
    assert _patch(client, headers, case_id, "VT-ANY", {"status": "initiated", "reason": REASON}).status_code == 404
    assert client.get("/api/lap/cases/BBG-2026-999999/verifications", headers=headers).status_code == 404


def test_deleting_the_case_removes_its_verifications(client: TestClient):
    headers, case_id = _case(client)
    _list(client, headers, case_id)
    deleted = client.request("DELETE", f"/api/cases/{case_id}", json={"reason": "Opened by mistake"}, headers=headers)
    assert deleted.status_code in (200, 204), deleted.text
    conn = db.connect(_root())
    try:
        assert conn.execute("SELECT COUNT(*) FROM lap_verifications WHERE case_id = ?", (case_id,)).fetchone()[0] == 0
    finally:
        conn.close()


# --- The configuration and the store ---


def _raw() -> dict:
    return yaml.safe_load(verification_config.PATH.read_text(encoding="utf-8"))


def _terms() -> dict:
    return yaml.safe_load(verification_config.TERMINOLOGY.read_text(encoding="utf-8"))


@pytest.mark.parametrize("change, words", [
    (lambda r: r["kinds"][0].update(label="lap.verifications.kind.nowhere"), "not a key of terminology"),
    (lambda r: r["kinds"][0].update(scope="district"), "scope"),
    (lambda r: r["kinds"][0].update(scope="applicant"), "who"),
    (lambda r: r["kinds"][0].update(occupancy=["self_occupied_residence"], scope="case"), "occupancy"),
    (lambda r: r["kinds"][0]["report"].update(contains="office"), "go together"),
    (lambda r: r["kinds"][1].pop("slot_label"), "slot_label"),
    (lambda r: r.update(outcome_from="proposed"), "outcome_from"),
    (lambda r: r.update(outcome_from="filed"), "outcome_from"),
    (lambda r: r["valuers"]["bands"].reverse(), "upper limit"),
    (lambda r: r["valuers"]["bands"].insert(1, {"up_to_inr": 5_000_000, "count": 1}), "rise"),
    (lambda r: r["statuses"].append({"id": "read", "label": "lap.verifications.status.read"}), "once"),
    (lambda r: r.update(extra=True), "extra"),
])
def test_a_configuration_that_does_not_hold_together_is_refused(change, words: str):
    raw = _raw()
    change(raw)
    with pytest.raises(VerificationConfigError, match=words):
        parse(raw, _terms())


def test_the_shipped_configuration_and_its_labels_are_read():
    config = parse(_raw(), _terms())
    assert [k.id for k in config.kinds] == ["legal", "technical", "fi_residence", "fi_property", "fi_office", "rcu"]


def test_a_store_carried_past_31_without_the_table_gets_it(tmp_path: Path):
    conn = db.connect(tmp_path)
    try:
        conn.execute("DROP TABLE lap_verifications")
        conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
    finally:
        conn.close()
    conn = db.connect(tmp_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"lap_verifications", "lap_verification_packs"} <= tables
        columns = {r[1] for r in conn.execute("PRAGMA table_info(lap_verifications)")}
        assert {"outcome_read", "outcome_read_evidence", "linked_by"} <= columns
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO lap_verifications (id, case_id, kind, scope, status, proposed_at, not_needed) "
                         "VALUES ('x', 'c', 'legal', 'p1', 'proposed', 'now', 'lost')")
    finally:
        conn.close()


# --- Field (FI) verifications of the applicants and the property (L-15.1) ---


def _people_case(client: TestClient, applicants: list[dict], places: list[dict] | None = None) -> tuple[dict, str]:
    payload = body(applicants, places)
    payload["loan"]["loan_amount_inr"] = 8_500_000
    return create(client, payload)


def _fi(view: dict, kind: str) -> list[str]:
    return [t["scope"] for t in view["tasks"] if t["kind"] == kind and t["needed"]]


def test_a_residence_fi_for_every_applicant_whose_income_counts_and_an_office_fi_for_the_self_employed(
        client: TestClient):
    headers, case_id = _people_case(client, [
        applicant("Meera Joshi", "senp", pan=PAN_A),
        applicant("Ravi Joshi", "salaried", role="co_applicant"),
        applicant("Sunita Joshi", "non_earning", role="co_applicant"),
        applicant("Kiran Joshi", "sep", role="guarantor"),
        applicant("Joshi Traders", "non_individual", role="co_applicant"),
    ])
    view = _list(client, headers, case_id)
    assert _fi(view, "fi_residence") == ["a1", "a2"]
    assert _fi(view, "fi_office") == ["a1", "a5"]      # a company borrower gets an office or business visit too
    assert _task(view, "fi_residence", "a2")["scope_label"] == "Ravi Joshi · Co-applicant"
    assert {k["id"]: k["scope"] for k in view["kinds"]}["fi_residence"] == "applicant"
    assert [t["scope"] for t in view["tasks"] if t["kind"] in ("fi_residence", "fi_office")] == ["a1", "a1", "a2", "a5"]


def test_the_property_gets_a_residence_fi_only_when_self_occupied(client: TestClient):
    headers, case_id = _people_case(client, [applicant("Meera Joshi", "senp", pan=PAN_A)], [
        {"city": "Pune", "pin": "411038", "occupancy": "self_occupied_residence"},
        {"city": "Nashik", "pin": "422001", "occupancy": "rented"},
        {"city": "Thane", "pin": "400601"},
    ])
    assert _fi(_list(client, headers, case_id), "fi_property") == ["p1"]


def test_an_applicant_taken_off_keeps_their_fi_no_longer_needed(client: TestClient):
    headers, case_id = _people_case(client, [applicant("Meera Joshi", "senp", pan=PAN_A),
                                              applicant("Ravi Joshi", "salaried", role="co_applicant")])
    view = _list(client, headers, case_id)
    task = _task(view, "fi_residence", "a2")
    assert _patch(client, headers, case_id, task["id"], {"status": "initiated", "vendor": "Apex Field Services",
                                                          "reason": REASON}).status_code == 200
    _sql("DELETE FROM lap_applicants WHERE case_id = ? AND key = ?", (case_id, "a2"))
    kept = _task(_list(client, headers, case_id), "fi_residence", "a2")
    assert (kept["id"], kept["needed"], kept["not_needed"], kept["status"], kept["scope_label"]) == (
        task["id"], False, "not_proposed", "initiated", "Ravi Joshi · Co-applicant")


def test_a_configured_profile_that_is_not_the_forms_is_refused():
    config = parse(_raw(), _terms())
    verification_config.check_against_form(config, {"salaried", "sep", "senp", "non_individual", "non_earning"},
                                           {"self_occupied_residence"})
    with pytest.raises(VerificationConfigError, match="'senp' is not a profile"):
        verification_config.check_against_form(config, {"salaried", "sep"}, {"self_occupied_residence"})
    with pytest.raises(VerificationConfigError, match="is not an occupancy"):
        verification_config.check_against_form(config, {"sep", "senp", "non_individual"}, set())


# --- A received report is offered for its task and linked with the task's update (L-15.4) ---


def _fi_report(case_id: str, applicant_name: str, fi_type: str, address: str = "Flat 4, Shivaji Nagar, Pune 411005"):
    add_doc(_root(), case_id, "fi_report", {"applicant_name": applicant_name, "fi_type": fi_type,
                                            "address_verified": address, "outcome": "Positive"})


def test_a_received_report_is_offered_for_the_task_it_answers_and_linked_by_an_update(client: TestClient):
    headers, case_id = _people_case(client, [applicant("Meera Joshi", "senp", pan=PAN_A),
                                              applicant("Ravi Joshi", "salaried", role="co_applicant")])
    before = _list(client, headers, case_id)
    assert all(t["reports"] == [] for t in before["tasks"])
    _fi_report(case_id, "Meera S. Joshi", "Residence FI")
    _fi_report(case_id, "Meera Joshi", "Office FI", "Joshi Clinic, FC Road, Pune 411004")
    legal = add_doc(_root(), case_id, "title_search_report", {"advocate": "Kulkarni and Associates",
                                                              "opinion": "Clear"})
    view = _list(client, headers, case_id)
    types = {d["id"]: d["types"] for d in view["documents"]}
    residence = _task(view, "fi_residence", "a1")["reports"]
    office = _task(view, "fi_office", "a1")["reports"]
    assert [types[i] for i in residence] == [["fi_report"]] and [types[i] for i in office] == [["fi_report"]]
    assert residence != office
    assert _task(view, "fi_residence", "a2")["reports"] == []
    assert _task(view, "legal", "p1")["reports"] == [legal]
    assert _task(view, "technical", "p1")["reports"] == [] and _task(view, "rcu", "case")["reports"] == []

    # The one report that answers Meera's residence visit is linked by the engine; a person records the outcome.
    task = _task(view, "fi_residence", "a1")
    assert (task["document_id"], task["linked_by"], task["status"]) == (residence[0], "system", "read")
    assert _task(view, "fi_residence", "a2")["document_id"] is None
    linked = _patch(client, headers, case_id, task["id"], {"outcome": "positive", "reason": REASON})
    assert linked.status_code == 200, linked.text
    done = _task(linked.json(), "fi_residence", "a1")
    assert (done["document_id"], done["outcome"], done["outcome_read"]) == (residence[0], "positive", "positive")
    [entry] = _log(case_id, "lap.verification.changed")
    assert entry["detail"]["changed"] == {"outcome": {"before": None, "after": "positive"}}


def test_a_report_that_does_not_say_what_it_is_or_whom_it_is_about_is_offered_for_every_applicant(
        client: TestClient):
    headers, case_id = _people_case(client, [applicant("Meera Joshi", "senp", pan=PAN_A),
                                              applicant("Ravi Joshi", "salaried", role="co_applicant")])
    doc = add_doc(_root(), case_id, "fi_report", {"outcome": "Positive"})
    view = _list(client, headers, case_id)
    for kind, scope in (("fi_residence", "a1"), ("fi_residence", "a2"), ("fi_office", "a1")):
        assert _task(view, kind, scope)["reports"] == [doc]


def test_a_property_fi_is_offered_only_the_report_of_its_own_address(client: TestClient):
    headers, case_id = _people_case(client, [applicant("Meera Joshi", "senp", pan=PAN_A)], [
        {"city": "Pune", "pin": "411038", "occupancy": "self_occupied_residence"}])
    _fi_report(case_id, "Meera Joshi", "Residence FI", "Flat 9, Kothrud, Pune 411038")
    _fi_report(case_id, "Meera Joshi", "Residence FI", "Bungalow 2, Camp, Nashik 422001")
    view = _list(client, headers, case_id)
    assert len(_task(view, "fi_property", "p1")["reports"]) == 1
    assert len(_task(view, "fi_residence", "a1")["reports"]) == 2


def test_a_store_that_has_the_table_but_not_the_reading_columns_gets_them_without_losing_a_task(tmp_path: Path):
    conn = db.connect(tmp_path)
    try:
        conn.execute("ALTER TABLE lap_verifications DROP COLUMN linked_by")
        conn.execute("DROP TABLE lap_verification_packs")
        conn.execute(f"PRAGMA user_version = {len(db.MIGRATIONS)}")
    finally:
        conn.close()
    conn = db.connect(tmp_path)
    try:
        assert "linked_by" in {r[1] for r in conn.execute("PRAGMA table_info(lap_verifications)")}
        assert conn.execute("SELECT COUNT(*) FROM lap_verification_packs").fetchone()[0] == 0
    finally:
        conn.close()

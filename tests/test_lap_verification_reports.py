"""Loan against property: a verification's report received and read by the engine (docs/lap-functional-requirements.md
L-15.4 to L-15.6): one report that answers one task is linked to it; two valuers take their reports in upload order;
several candidates are never guessed; a person's link is never replaced; the outcome the report's words mean is read
apart from the outcome a person records; no status moves back; a review item is raised for an outcome that needs it
and closed when the task is reviewed. Every name is fictional."""

from __future__ import annotations

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import db
from engine.lap import verification_config
from engine.lap.verification_config import VerificationConfig, VerificationConfigError, parse
from tests.conftest import MANAGER, RM, new_case, sign_in
from tests.test_lap_verifications import REASON, _case, _list, _log, _patch, _root, _task
from tests.triangulation import add_doc

TITLE = {"advocate": "Kulkarni and Associates", "opinion": "Clear", "period_searched": "1995 to 2026"}


def _upload(document_id: str, at: str) -> None:
    conn = db.connect(_root())
    try:
        conn.execute("UPDATE files SET uploaded_at = ? WHERE id = (SELECT file_id FROM documents WHERE id = ?)",
                     (at, document_id))
    finally:
        conn.close()


def _items(case_id: str, kind: str = "verification") -> list[dict]:
    conn = db.connect(_root())
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM review_items WHERE case_id = ? AND kind = ? "
                                              "ORDER BY created_at", (case_id, kind))]
    finally:
        conn.close()


def _legal(view: dict, scope: str = "p1") -> dict:
    return _task(view, "legal", scope)


# --- The words of a report read as an outcome ---


@pytest.mark.parametrize("said, outcome", [
    ("Clear", "clear"), ("CLEAR", "clear"), ("Not clear", "not_clear"), ("Title is not clear", "not_clear"),
    ("Clear with conditions", "clear_with_conditions"), ("Marketable title", "clear"), ("Unclear", "not_clear"),
    ("Cleared the formalities", None), ("", None), (None, None),
])
def test_the_opinion_is_read_longest_words_first_and_never_guessed(said: str | None, outcome: str | None):
    config = verification_config.load_verification_config()
    assert config.kind("legal").report.read.outcome_of(said) == outcome


@pytest.mark.parametrize("said, outcome", [("Positive", "positive"), ("NEGATIVE - not found", "negative"),
                                           ("Refer to RCU", "refer"), ("Satisfactory", None)])
def test_a_field_visit_outcome_is_read(said: str, outcome: str | None):
    config = verification_config.load_verification_config()
    assert config.kind("fi_residence").report.read.outcome_of(said) == outcome


def _raw() -> dict:
    return yaml.safe_load(verification_config.PATH.read_text(encoding="utf-8"))


def _terms() -> dict:
    return yaml.safe_load(verification_config.TERMINOLOGY.read_text(encoding="utf-8"))


@pytest.mark.parametrize("change, words", [
    (lambda r: r["kinds"][0]["outcomes"].append("excellent"), "not an outcome"),
    (lambda r: r["kinds"][0]["report"]["read"]["outcomes"][0].update(outcome="positive"), "one of the kind's"),
    (lambda r: r.update(review_outcomes=["amber"]), "not an outcome"),
    (lambda r: r["kinds"][0].pop("outcomes"), "outcomes"),
    (lambda r: r["kinds"][0]["report"]["show"]["fields"].append({"field": "no_such_label_anywhere"}),
     "not a key of terminology"),
    (lambda r: r["rcu"]["rules"][0].update(share=1.5), "share"),
])
def test_a_configuration_with_a_bad_outcome_or_field_is_refused(change, words: str):
    raw = _raw()
    change(raw)
    with pytest.raises(VerificationConfigError, match=words):
        parse(raw, _terms())


def test_each_kind_names_its_outcomes_and_a_company_borrower_gets_an_office_fi():
    config: VerificationConfig = verification_config.load_verification_config()
    assert config.kind("legal").outcomes == ["clear", "clear_with_conditions", "not_clear"]
    assert config.kind("rcu").outcomes == ["positive", "negative", "refer"]
    assert "non_individual" in config.kind("fi_office").who.profiles
    assert config.review_outcomes == ["negative", "refer", "not_clear"]


# --- Receive (L-15.4) ---


def test_one_report_that_answers_one_task_is_linked_with_its_upload_date_by_the_system(client: TestClient):
    headers, case_id = _case(client)
    document = add_doc(_root(), case_id, "title_search_report", TITLE)
    _upload(document, "2026-12-01T09:30:00Z")
    task = _legal(_list(client, headers, case_id))
    assert (task["document_id"], task["status"], task["linked_by"]) == (document, "read", "system")
    assert task["date_report_received"] == "2026-12-01"
    [entry] = _log(case_id, "lap.verification.received")
    assert entry["actor"] == "system"
    assert entry["detail"]["document_id"] == document and entry["detail"]["date_report_received"] == "2026-12-01"
    assert entry["detail"]["status"] == {"before": "proposed", "after": "report_received"}


def test_listing_again_links_and_logs_nothing_more(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", TITLE)
    first = _list(client, headers, case_id)
    assert _list(client, headers, case_id) == first
    assert len(_log(case_id, "lap.verification.received")) == 1 and len(_log(case_id, "lap.verification.read")) == 1


def test_two_valuers_take_their_reports_in_the_order_they_were_uploaded(client: TestClient):
    headers, case_id = _case(client, amount=15_000_000)
    later = add_doc(_root(), case_id, "valuation_report", {"valuer": "Deshmukh Valuers"})
    earlier = add_doc(_root(), case_id, "valuation_report", {"valuer": "Kale Associates"})
    _upload(later, "2026-12-03T10:00:00Z")
    _upload(earlier, "2026-12-02T10:00:00Z")
    view = _list(client, headers, case_id)
    assert _task(view, "technical", "p1", 1)["document_id"] == earlier
    assert _task(view, "technical", "p1", 2)["document_id"] == later
    assert _task(view, "technical", "p1", 1)["date_report_received"] == "2026-12-02"


def test_one_valuation_for_two_valuers_goes_to_the_first(client: TestClient):
    headers, case_id = _case(client, amount=15_000_000)
    document = add_doc(_root(), case_id, "valuation_report", {})
    view = _list(client, headers, case_id)
    assert _task(view, "technical", "p1", 1)["document_id"] == document
    assert _task(view, "technical", "p1", 2)["document_id"] is None


def test_a_report_that_could_answer_several_tasks_is_offered_never_guessed(client: TestClient):
    headers, case_id = _case(client, places=2)
    first = add_doc(_root(), case_id, "title_search_report", TITLE)
    second = add_doc(_root(), case_id, "title_search_report", TITLE)
    view = _list(client, headers, case_id)
    for scope in ("p1", "p2"):
        task = _legal(view, scope)
        assert task["document_id"] is None and task["status"] == "proposed"
        assert sorted(task["reports"]) == sorted([first, second])
    assert _log(case_id, "lap.verification.received") == []


def test_two_reports_for_one_task_are_never_guessed(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", TITLE)
    add_doc(_root(), case_id, "title_search_report", TITLE)
    task = _legal(_list(client, headers, case_id))
    assert task["document_id"] is None and len(task["reports"]) == 2


def test_a_persons_link_is_never_replaced_and_a_cleared_link_is_not_made_again(client: TestClient):
    headers, case_id = _case(client)
    first = add_doc(_root(), case_id, "title_search_report", {**TITLE, "opinion": "Not clear"})
    second = add_doc(_root(), case_id, "title_search_report", TITLE)
    view = _list(client, headers, case_id)
    task_id = _legal(view)["id"]
    assert _legal(view)["document_id"] is None            # two candidates: not guessed
    linked = _patch(client, headers, case_id, task_id, {"document_id": second, "reason": REASON})
    got = _legal(linked.json())
    assert (got["document_id"], got["linked_by"], got["outcome_read"]) == (second, "arjun-deshpande", "clear")
    add_doc(_root(), case_id, "title_search_report", TITLE)
    assert _legal(_list(client, headers, case_id))["document_id"] == second
    cleared = _patch(client, headers, case_id, task_id, {"document_id": None, "reason": REASON})
    assert _legal(cleared.json())["document_id"] is None and _legal(cleared.json())["outcome_read"] is None
    assert first and _legal(_list(client, headers, case_id))["document_id"] is None


def test_a_single_report_is_linked_by_the_system_and_a_person_relinking_it_is_recorded_as_theirs(client: TestClient):
    headers, case_id = _case(client)
    mine = add_doc(_root(), case_id, "title_search_report", TITLE)
    task = _legal(_list(client, headers, case_id))
    assert task["linked_by"] == "system"
    other = add_doc(_root(), case_id, "title_search_report", {**TITLE, "opinion": "Not clear"})
    assert _legal(_list(client, headers, case_id))["document_id"] == mine
    swapped = _patch(client, headers, case_id, task["id"], {"document_id": other, "reason": REASON})
    got = _legal(swapped.json())
    assert (got["document_id"], got["linked_by"], got["outcome_read"]) == (other, "arjun-deshpande", "not_clear")


# --- Read ---


def test_the_outcome_is_read_with_its_evidence_apart_from_the_outcome_a_person_records(client: TestClient):
    headers, case_id = _case(client)
    document = add_doc(_root(), case_id, "title_search_report", {**TITLE, "opinion": "Not clear"}, page=3)
    task = _legal(_list(client, headers, case_id))
    assert (task["status"], task["outcome"], task["outcome_read"]) == ("read", None, "not_clear")
    evidence = task["outcome_read_evidence"]
    assert (evidence["field"], evidence["value"], evidence["document_id"], evidence["page"]) == (
        "opinion", "Not clear", document, 3)
    [entry] = _log(case_id, "lap.verification.read")
    assert entry["actor"] == "system" and entry["detail"]["outcome_read"] == "not_clear"
    confirmed = _patch(client, headers, case_id, task["id"], {"outcome": "not_clear", "reason": REASON})
    got = _legal(confirmed.json())
    assert (got["outcome"], got["outcome_read"], got["status"]) == ("not_clear", "not_clear", "read")


def test_a_report_whose_words_mean_no_outcome_is_linked_but_not_read(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", {**TITLE, "opinion": "See annexure"})
    task = _legal(_list(client, headers, case_id))
    assert (task["status"], task["outcome_read"], task["flagged"]) == ("report_received", None, False)


def test_a_value_awaiting_review_is_read_and_marked(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", TITLE, pending={"opinion"})
    task = _legal(_list(client, headers, case_id))
    assert task["outcome_read_evidence"]["awaiting_review"] is True
    shown = {v["field"]: v for v in task["report"]["primary"]["values"]}
    assert shown["opinion"]["awaiting_review"] is True and shown["advocate"]["awaiting_review"] is False


def test_a_correction_changes_what_is_read_and_a_person_s_correction_wins(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", TITLE, corrected={"opinion": "Not clear"})
    assert _legal(_list(client, headers, case_id))["outcome_read"] == "not_clear"


def test_no_status_moves_back_and_only_a_person_sets_reviewed(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", TITLE)
    task = _legal(_list(client, headers, case_id))
    assert task["status"] == "read"
    reviewed = _patch(client, headers, case_id, task["id"], {"status": "reviewed", "outcome": "clear",
                                                             "reason": REASON})
    assert _legal(reviewed.json())["status"] == "reviewed"
    assert _legal(_list(client, headers, case_id))["status"] == "reviewed"
    # A person sends it back to "initiated": the engine does not move it forward again by itself.
    back = _patch(client, headers, case_id, task["id"], {"status": "initiated", "outcome": None, "reason": REASON})
    assert _legal(back.json())["status"] == "initiated"
    assert _legal(_list(client, headers, case_id))["status"] == "initiated"


def test_an_outcome_a_kind_does_not_have_is_refused(client: TestClient):
    headers, case_id = _case(client)
    view = _list(client, headers, case_id)
    legal, technical = _legal(view), _task(view, "technical", "p1")
    assert _patch(client, headers, case_id, legal["id"], {"status": "read", "outcome": "positive",
                                                          "reason": REASON}).status_code == 422
    assert _patch(client, headers, case_id, technical["id"], {"status": "read", "outcome": "clear",
                                                              "reason": REASON}).status_code == 422
    assert _patch(client, headers, case_id, technical["id"], {"status": "read", "outcome": "refer",
                                                              "reason": REASON}).status_code == 200


# --- What the report says ---


def test_the_report_panel_has_values_pages_tables_and_the_related_documents(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", {
        **TITLE, "owners": ["Meera Joshi", "Ravi Joshi"], "enrolment_number": "MAH/1234/2001",
        "chain_of_title": [{"date": "2001", "instrument": "Sale deed", "from": "A", "to": "Meera Joshi"},
                           {"date": "2012", "instrument": "Gift deed", "from": "Meera Joshi", "to": "Ravi Joshi"}]},
        page=2)
    add_doc(_root(), case_id, "encumbrance_certificate", {"certificate_number": "EC-77", "period_from": "01/04/1995"})
    report = _legal(_list(client, headers, case_id))["report"]
    values = {v["field"]: v for v in report["primary"]["values"]}
    assert values["owners"]["value"] == "Meera Joshi, Ravi Joshi" and values["owners"]["page"] == 2
    assert values["enrolment_number"]["value"] == "MAH/1234/2001"
    assert "sro_offices" not in values                    # an optional field the report does not have
    assert values["period_searched"]["value"] == "1995 to 2026"
    assert values["encumbrances_found"]["value"] is None  # a key field not read is shown, as not read
    [chain] = report["primary"]["tables"]
    assert chain["rows"][1][:3] == ["2012", "Gift deed", "Meera Joshi"] and chain["pages"] == [2, 2]
    [ec] = report["related"]
    assert ec["type"] == "encumbrance_certificate"
    assert {v["field"]: v["value"] for v in ec["values"]}["certificate_number"] == "EC-77"
    assert report["related_missing"] == ["lap.verifications.related.cersai_search_report"]


# --- A review item (L-15.6) ---


def test_a_negative_outcome_raises_a_review_item_until_the_task_is_reviewed(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", {**TITLE, "opinion": "Not clear"})
    view = _list(client, headers, case_id)
    task = _legal(view)
    assert task["flagged"] is True
    [item] = _items(case_id)
    assert (item["status"], item["ref"]) == ("open", f"verification:{task['id']}")
    assert "Not clear" in item["summary"] and task["review_item_id"] == item["id"]
    assert len(_items(case_id)) == 1 and _list(client, headers, case_id) and len(_items(case_id)) == 1
    done = _patch(client, headers, case_id, task["id"], {"status": "reviewed", "outcome": "not_clear",
                                                         "reason": REASON})
    assert done.status_code == 200, done.text
    [closed] = _items(case_id)
    assert closed["status"] == "decided" and closed["decided_by"] and _legal(done.json())["flagged"] is False
    assert _legal(done.json())["review_item_id"] is None


def test_a_positive_or_clear_outcome_raises_none_and_a_changed_outcome_closes_it(client: TestClient):
    headers, case_id = _case(client, places=1)
    view = _list(client, headers, case_id)
    technical = _task(view, "technical", "p1")
    ok = _patch(client, headers, case_id, technical["id"], {"status": "read", "outcome": "positive",
                                                            "reason": REASON})
    assert ok.status_code == 200 and _items(case_id) == []
    refer = _patch(client, headers, case_id, technical["id"], {"outcome": "refer", "reason": REASON})
    assert _task(refer.json(), "technical", "p1")["flagged"] is True and len(_items(case_id)) == 1
    fixed = _patch(client, headers, case_id, technical["id"], {"outcome": "positive", "reason": REASON})
    assert _task(fixed.json(), "technical", "p1")["flagged"] is False and _items(case_id)[0]["status"] == "decided"
    again = _patch(client, headers, case_id, technical["id"], {"outcome": "negative", "reason": REASON})
    assert _task(again.json(), "technical", "p1")["flagged"] is True and _items(case_id)[0]["status"] == "open"


def test_a_verification_item_is_decided_with_its_task_not_from_the_queue(client: TestClient):
    headers, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", {**TITLE, "opinion": "Not clear"})
    _list(client, headers, case_id)
    [item] = _items(case_id)
    manager = sign_in(client, MANAGER)
    response = client.post(f"/api/review/{item['id']}/decision", json={"decision": "confirm"}, headers=manager)
    assert response.status_code == 422, response.text


def test_a_business_banking_case_has_no_verification_items(client: TestClient):
    headers = sign_in(client, RM)
    created = client.post("/api/cases", json=new_case(), headers=headers)
    assert created.status_code == 201, created.text
    assert _items(created.json()["id"]) == []

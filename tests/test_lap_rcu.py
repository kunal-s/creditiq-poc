"""Loan against property: which documents go to risk containment, and why (docs/lap-functional-requirements.md L-15.2):
by rule and loan band; the order does not depend on upload order; each risk addition (integrity, a label that does not
match, the differing side of a failed cross-check) with its reason; the pack fixed when risk containment is initiated and
what the rules pick afterwards shown as added. Every name is fictional."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from engine import db
from engine.lap import rcu, verification_config
from tests.test_lap_verifications import REASON, _case, _list, _log, _patch, _root, _task
from tests.triangulation import add_doc


def _sample(case_id: str, amount: int | None = 8_500_000):
    conn = db.connect(_root())
    try:
        return rcu.sample(conn, verification_config.load_verification_config(), case_id, amount)
    finally:
        conn.close()


def _sql(sql: str, params: tuple = ()) -> None:
    conn = db.connect(_root())
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


def _by_reason(picks, code: str) -> list[str]:
    return [p.document_id for p in picks if code in {r.code for r in p.reasons}]


def test_each_rule_takes_its_share_of_its_types_with_a_minimum(client: TestClient):
    _, case_id = _case(client)
    slips = [add_doc(_root(), case_id, "salary_slip", {}) for _ in range(3)]
    kyc = [add_doc(_root(), case_id, "pan_card", {}) for _ in range(4)]
    bank = [add_doc(_root(), case_id, "bank_statement", {}) for _ in range(3)]
    title = [add_doc(_root(), case_id, "property_title", {}) for _ in range(2)]
    picks = _sample(case_id)
    assert sorted(_by_reason(picks, "income")) == sorted(slips)       # all income documents above INR 50 lakh
    assert len(_by_reason(picks, "kyc")) == 1 and set(_by_reason(picks, "kyc")) <= set(kyc)    # 25%, at least one
    assert len(_by_reason(picks, "bank")) == 2 and set(_by_reason(picks, "bank")) <= set(bank)  # 50% of 3, rounded up
    assert sorted(_by_reason(picks, "property")) == sorted(title)
    assert all(p.reasons for p in picks)


def test_the_income_rule_applies_only_above_its_band(client: TestClient):
    _, case_id = _case(client)
    add_doc(_root(), case_id, "salary_slip", {})
    assert _by_reason(_sample(case_id, 5_000_000), "income") == []        # not above INR 50 lakh
    assert len(_by_reason(_sample(case_id, 5_000_001), "income")) == 1
    assert _by_reason(_sample(case_id, None), "income") == []             # no amount: a band rule does not apply


def test_the_choice_does_not_depend_on_the_order_files_were_uploaded_in(client: TestClient):
    _, case_id = _case(client)
    kyc = [add_doc(_root(), case_id, "pan_card", {}) for _ in range(8)]
    before = _sample(case_id)
    for i, doc in enumerate(kyc):    # upload order reversed
        _sql("UPDATE files SET uploaded_at = ? WHERE id = (SELECT file_id FROM documents WHERE id = ?)",
             (f"2026-12-0{8 - i}T10:00:00Z", doc))
        _sql("UPDATE documents SET created_at = ? WHERE id = ?", (f"2026-12-0{8 - i}T10:00:00.000000Z", doc))
    after = _sample(case_id)
    assert [p.document_id for p in before] == [p.document_id for p in after]
    assert len(before) == 2    # 25% of 8
    ranked = sorted(kyc, key=lambda d: rcu.order_key(case_id, d))
    assert [p.document_id for p in after] == ranked[:2]


def test_each_risk_addition_names_its_reason_and_a_document_keeps_every_reason(client: TestClient):
    _, case_id = _case(client)
    kyc = sorted([add_doc(_root(), case_id, "pan_card", {"pan": "AAAPJ1234C"}) for _ in range(4)],
                 key=lambda d: rcu.order_key(case_id, d))
    chosen, others = kyc[0], kyc[1:]
    flagged, mismatched, differing = others
    _sql("UPDATE files SET integrity_recommendation = 'high_risk_indicators' "
         "WHERE id = (SELECT file_id FROM documents WHERE id = ?)", (flagged,))
    _sql("UPDATE documents SET label_mismatch = 1 WHERE id = ?", (mismatched,))
    _sql("UPDATE documents SET label_mismatch = 1 WHERE id = ?", (chosen,))
    fv = "FV-DIFFERING"
    _sql("INSERT INTO field_values (id, case_id, document_id, field, value, method, status) "
         "VALUES (?, ?, ?, 'pan', '\"AAAPJ1234C\"', 'deterministic', 'accepted')", (fv, case_id, differing))
    _sql("INSERT INTO findings (id, case_id, rule_id, title, outcome, severity, blocking, explanation, sides) "
         "VALUES ('F1', ?, 'XL-01', 'PAN differs between documents', 'fail', 'high', 0, 'x', ?)",
         (case_id, json.dumps([{"label": "a", "value": "x", "differs": False},
                               {"label": "b", "value": "y", "differs": True, "field_ids": [fv]}])))
    picks = {p.document_id: {r.code: r for r in p.reasons} for p in _sample(case_id)}
    assert set(picks) == set(kyc)
    assert set(picks[chosen]) == {"kyc", "label_mismatch"}          # a rule's pick with a risk reason too
    assert picks[flagged].keys() == {"integrity"} and picks[flagged]["integrity"].detail == "high_risk_indicators"
    assert picks[mismatched].keys() == {"label_mismatch"}
    assert picks[differing].keys() == {"failed_finding"}
    assert picks[differing]["failed_finding"].detail == "PAN differs between documents"


def test_the_verification_reports_themselves_are_not_sampled(client: TestClient):
    _, case_id = _case(client)
    add_doc(_root(), case_id, "title_search_report", {})
    add_doc(_root(), case_id, "fi_report", {})
    assert _sample(case_id) == []


def test_the_pack_is_fixed_when_risk_containment_is_initiated_and_later_picks_show_as_added(client: TestClient):
    headers, case_id = _case(client)
    first = add_doc(_root(), case_id, "property_title", {})
    task = _task(_list(client, headers, case_id), "rcu", "case")
    assert task["rcu"]["frozen_at"] is None and [p["document_id"] for p in task["rcu"]["picks"]] == [first]
    done = _patch(client, headers, case_id, task["id"], {"status": "initiated", "reason": REASON})
    assert done.status_code == 200, done.text
    pack = _task(done.json(), "rcu", "case")["rcu"]
    assert pack["frozen_at"] and [(p["document_id"], p["added_since_initiation"]) for p in pack["picks"]] == [
        (first, False)]
    [entry] = _log(case_id, "lap.rcu.pack_frozen")
    assert entry["detail"]["documents"] == [first]
    later = add_doc(_root(), case_id, "property_title", {})
    again = _patch(client, headers, case_id, task["id"], {"vendor": "Risk unit", "reason": REASON})
    pack = _task(again.json(), "rcu", "case")["rcu"]
    assert sorted((p["document_id"], p["added_since_initiation"]) for p in pack["picks"]) == sorted(
        [(first, False), (later, True)])
    assert len(_log(case_id, "lap.rcu.pack_frozen")) == 1


# --- The pack (L-15.3) ---


def test_a_pack_lists_the_documents_with_their_reasons_and_masks_identifiers_and_comes_as_a_pdf(client: TestClient):
    headers, case_id = _case(client)
    title = add_doc(_root(), case_id, "property_title", {})
    view = _list(client, headers, case_id)
    rcu_task, legal = _task(view, "rcu", "case"), _task(view, "legal", "p1")
    pack = client.get(f"/api/lap/cases/{case_id}/verifications/{rcu_task['id']}/pack", headers=headers)
    assert pack.status_code == 200, pack.text
    body = pack.json()
    assert body["kind"] == "rcu" and body["provisional"] is True
    assert [(d["types"], [r for r in d["reasons"]]) for d in body["documents"]] == [
        (["property_title"], ["lap.verifications.rcu.rule.property"])]
    once = client.get(f"/api/lap/cases/{case_id}/verifications/{legal['id']}/pack", headers=headers).json()
    assert [d["types"] for d in once["documents"]] == [["property_title"]] and title
    people = client.get(f"/api/lap/cases/{case_id}/verifications/{_task(view, 'fi_office', 'a1')['id']}/pack",
                        headers=headers).json()
    assert all("ABCDE1234F" not in str(v) for v in (people["facts"], people["contacts"]))
    document = client.get(f"/api/lap/cases/{case_id}/verifications/{rcu_task['id']}/pack.pdf", headers=headers)
    assert document.status_code == 200 and document.content.startswith(b"%PDF")
    assert client.get(f"/api/lap/cases/{case_id}/verifications/VT-NONE/pack", headers=headers).status_code == 404

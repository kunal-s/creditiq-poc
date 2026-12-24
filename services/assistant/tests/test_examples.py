"""The design page's example questions end to end (plan story 7.3): a scripted model, the fake engine and the real
check, so each answer's confidence is the one the check gives for those figures."""

import json

import pytest

from .fakes import CASE, completion, final


def turn(harness, question, calls, answer, sources, *, chat_id=None, token="t-analyst", cannot=False, explanation=""):
    steps = ([completion(calls=calls)] if calls else []) + [final(answer, sources, cannot=cannot, explanation=explanation)]
    harness.script(*steps)
    r = harness.ask(question, chat_id=chat_id, token=token)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("question, calls, answer, sources", [
    ("Which documents are missing?", [("get_document_checklist", {})],
     "Income tax returns (blocking) and the rent agreement are missing. The document check is at 50%.", ["R1"]),
    ("Does GST match the ITR?", [("get_cross_check_results", {})],
     "No. GST sales of 52 cr are 9.6% away from the revenue of 47 cr, a gap of 5 cr; one such check is still open.", ["R1"]),
    ("How many cheque returns were there?", [("get_bank_conduct", {"topics": ["returns"]})],
     "There were 2 cheque returns, worth 0.03 cr in all, both in 2026-02.", ["R1"]),
    ("Who are the directors?", [("get_parties", {})],
     "Meera Iyer is the director; Ravi Iyer is a guarantor.", ["R1"]),
    ("What is the turnover trend?", [("get_financial_lines", {"lines": ["revenue_from_operations"]})],
     "Revenue rose from 45 cr in FY2025 to 52 cr in FY2026.", ["R1"]),
])
def test_examples_are_high(harness, question, calls, answer, sources):
    body = turn(harness, question, calls, answer, sources)
    assert body["confidence"] == "high", body
    assert body["tools_used"] == [c[0] for c in calls] and body["sources"]


def test_financial_health_notes_the_norm_that_could_not_be_assessed(harness):
    body = turn(harness, "How healthy are the financials?",
                [("calculate_ratio", {"ratio": "current ratio"}), ("get_policy_results", {}), ("get_cross_check_results", {})],
                "The current ratio is 1.34 in FY2026, above the norm of at least 1.33x. Interest coverage is 1.6x against "
                "a norm of at least 2x, a deviation. GST sales of 52 cr differ from revenue of 47 cr, and that check is open.",
                ["R1", "R2", "R3"])
    assert body["confidence"] == "medium" and body["notes"] == ["Some figures were missing: repayment schedule."]


def test_why_did_it_go_up_needs_the_figures_read_again(harness):
    first = turn(harness, "What is the current ratio?", [("calculate_ratio", {"ratio": "current ratio"})],
                 "The current ratio is 1.34 in FY2026, up from 1.21 in FY2025.", ["R1"])
    assert first["confidence"] == "high"
    reread = turn(harness, "Why did it go up?",
                  [("get_financial_lines", {"lines": ["current_assets", "current_liabilities"]})],
                  "Current assets rose to 4.1 cr in FY2026 from 3.8 cr in FY2025, while current liabilities fell to "
                  "3.06 cr from 3.14 cr.", ["R1"], chat_id=first["chat_id"])
    assert reread["confidence"] == "high"
    unread = turn(harness, "Why did it go up?", [],
                  "It went from 1.21 to 1.34 because current assets grew faster than current liabilities.", [],
                  chat_id=first["chat_id"])
    assert unread["confidence"] == "low" and unread["warning"]


def test_price_to_equity_takes_three_rounds_and_cannot_be_answered(harness):
    # Rounds count the answer too (plan 6.3): not listed, then a formula whose figure the case lacks, then the answer.
    harness.script(completion(calls=[("calculate_ratio", {"ratio": "price to equity"})]),
                   completion(calls=[("calculate_ratio", {"ratio": "price to equity", "formula": "share_price / net_worth"})]),
                   final("Price to equity cannot be worked out: the case holds no share price.", [], cannot=True))
    body = harness.ask("What is the price to equity ratio?").json()
    results = [json.loads(m["content"]) for m in harness.model.bodies[2]["messages"] if m["role"] == "tool"]
    assert [r["status"] for r in results] == ["not_listed", "refused"] and "share_price" in results[1]["reason"]
    assert body["rounds"] == 3 and body["cannot_answer"] and body["confidence"] == "high"


def test_an_rm_asking_for_a_ratio_is_told_the_role_cannot_see_it(harness):
    harness.script(completion(calls=[("calculate_ratio", {"ratio": "current ratio"})]),
                   final("Your role cannot see the case's ratios.", [], cannot=True))
    body = harness.ask("What is the current ratio?", token="t-rm").json()
    offered = {t["function"]["name"] for t in harness.model.bodies[0]["tools"]}
    tool = json.loads([m for m in harness.model.bodies[1]["messages"] if m["role"] == "tool"][0]["content"])
    assert "calculate_ratio" not in offered and tool["status"] == "refused" and "not available" in tool["reason"]
    assert not any(p.endswith("/spread") for p in harness.engine.calls) and body["cannot_answer"]

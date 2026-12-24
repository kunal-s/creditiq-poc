"""POST /chat and the history routes end to end, over the fake engine and a scripted model."""

import json
import sqlite3

import pytest

from assistant.model import ModelError

from .conftest import Harness
from .fakes import CASE, LAP_CASE, OTHER, completion, final


def ratio_turn(h, answer="The current ratio is 1.34 in FY2026.", sources=("R1",)):
    h.script(completion(calls=[("calculate_ratio", {"ratio": "current ratio", "years": ["FY2026"]})]),
             final(answer, list(sources)))


def test_health_needs_no_token(harness):
    r = harness.client.get("/health")
    assert r.status_code == 200 and r.json()["model_mode"] == "live"


def test_a_traced_answer_is_high_with_sources(harness):
    ratio_turn(harness)
    r = harness.ask("What is the current ratio?")
    body = r.json()
    assert r.status_code == 200, body
    assert body["confidence"] == "high" and body["warning"] is None
    assert body["case"] == {"id": CASE, "product": "BBG", "label": f"Asking about {CASE}"}
    assert body["sources"][0]["ref"] == "R1" and body["sources"][0]["tool"] == "calculate_ratio"
    item = next(i for i in body["sources"][0]["items"] if i["document"] == "D2" and i["page"] == 4)
    assert item["document_id"] and item["label"] and "period" in item       # named from the case card for the screen
    assert body["tools_used"] == ["calculate_ratio"] and body["rounds"] == 2


def test_the_model_sees_rules_card_question_then_tools(harness):
    ratio_turn(harness)
    harness.ask("What is the current ratio?")
    first, second = harness.model.bodies
    roles = [m["role"] for m in first["messages"]]
    assert roles == ["system", "system", "user"]
    assert first["messages"][1]["content"].startswith("Case card")
    assert set(first) <= {"model", "messages", "tools", "tool_choice", "temperature", "seed"}
    assert first["model"] == "case-assistant" and first["temperature"] == 0 and first["seed"] == 1
    tool_msg = second["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["ref"] == "R1"


def test_an_untraced_number_is_low_with_warning(harness):
    ratio_turn(harness, answer="The current ratio is 1.52 in FY2026.")
    body = harness.ask("What is the current ratio?").json()
    assert body["confidence"] == "low" and body["warning"]


def test_a_missing_figure_is_medium(harness):
    harness.script(completion(calls=[("calculate_ratio", {"ratio": "debt to ebitda"})]),
                   final("Debt to EBITDA is 2.00x in FY2026; FY2025 cannot be worked out.", ["R1"]))
    body = harness.ask("Debt to EBITDA?").json()
    assert body["confidence"] == "medium" and any("missing" in n for n in body["notes"])


def test_a_formula_not_bank_approved_is_medium(harness):
    harness.script(completion(calls=[("calculate_ratio", {"ratio": "quick ratio"})]),
                   completion(calls=[("calculate_ratio", {"ratio": "quick ratio", "years": ["FY2026"],
                                                          "formula": "current_assets / current_liabilities"})]),
                   final("Using that formula the quick ratio is 1.34 in FY2026 (not a bank-approved method).", ["R2"]))
    body = harness.ask("What is the quick ratio?").json()
    assert body["confidence"] == "medium" and any("bank-approved" in n for n in body["notes"])


def test_cannot_answer_with_no_numbers_is_high(harness):
    harness.script(final("The case has no repayment schedule, so DSCR cannot be worked out.", [], cannot=True))
    body = harness.ask("What is the DSCR?").json()
    assert body["confidence"] == "high" and body["sources"] == [] and body["cannot_answer"] is True


def test_a_reply_on_no_case_data_is_marked_cannot_answer_whatever_the_model_says(harness):
    harness.script(completion(calls=[("get_financial_lines", {"lines": ["total_borrowings"], "years": ["FY2025"]})]),
                   final("Total borrowings for FY2025 are not in the figures read.", ["R1"]))
    body = harness.ask("What were total borrowings in FY2025?").json()
    assert body["cannot_answer"] is True and body["confidence"] == "medium"


def test_another_case_in_the_question_is_refused_without_the_model(harness):
    body = harness.ask(f"Compare with {OTHER.lower()} please").json()
    assert body["answer"].startswith(f"I can only answer about {CASE}")
    assert harness.model.bodies == [] and body["tools_used"] == []


def test_same_case_id_in_the_question_is_fine(harness):
    ratio_turn(harness)
    assert harness.ask(f"Current ratio of {CASE}?").json()["confidence"] == "high"


@pytest.mark.parametrize("question, code", [("", "question_empty"), ("   ?? ", "question_empty"), ("🙂🙂 ", "question_empty"),
                                             ("x" * 2001, "question_too_long")])
def test_bad_questions(harness, question, code):
    r = harness.ask(question)
    assert r.status_code == 400 and r.json()["error"] == code


def test_gateway_errors(harness):
    assert harness.ask("hi", token=None).status_code == 401
    assert harness.ask("hi", token="nobody").json()["error"] == "not_signed_in"
    assert harness.ask("hi", case_id="BBG-2026-000555").json()["error"] == "case_not_found"
    assert harness.ask("hi", token="t-other").status_code == 404
    r = harness.client.post("/chat", json={"question": "hi"}, headers={"Authorization": "Bearer t-analyst"})
    assert r.json()["error"] == "case_missing"
    r = harness.client.post("/chat", content="not json", headers={"Authorization": "Bearer t-analyst"})
    assert r.json()["error"] == "bad_request"
    harness.engine.fail_transport.add("/api/auth/session")
    assert harness.ask("hi").status_code == 502


def test_lower_case_case_id_is_accepted(harness):
    ratio_turn(harness)
    assert harness.ask("Current ratio?", case_id=CASE.lower()).json()["case"]["id"] == CASE


def test_follow_up_sends_answers_only_of_this_chat(harness):
    ratio_turn(harness)
    chat_id = harness.ask("What is the current ratio?").json()["chat_id"]
    harness.script(final("It was 1.21 in FY2025.", []))
    harness.ask("And last year?", chat_id=chat_id)
    msgs = harness.model.bodies[-1]["messages"]
    assert [m["role"] for m in msgs] == ["system", "system", "user", "assistant", "user"]
    assert msgs[3]["content"] == "The current ratio is 1.34 in FY2026."
    assert "tool" not in json.dumps([m["role"] for m in msgs])


def test_history_keeps_only_the_last_answered_turns(harness, cfg):
    chat_id = None
    for i in range(cfg.runtime.limits.history_turns + 2):
        harness.script(final(f"Answer {i}.", [], cannot=True))
        harness.store.count_question = lambda *a: True
        chat_id = harness.ask(f"Question {i}", chat_id=chat_id).json()["chat_id"]
    harness.script(final("Done.", [], cannot=True))
    harness.ask("Last", chat_id=chat_id)
    msgs = harness.model.bodies[-1]["messages"]
    assert len(msgs) == 2 + 2 * cfg.runtime.limits.history_turns + 1
    assert msgs[2]["content"] == "Question 2"


def test_a_chat_is_private_to_its_user_and_case(harness):
    ratio_turn(harness)
    chat_id = harness.ask("Current ratio?").json()["chat_id"]
    harness.engine.routes[f"/api/cases/{CASE}"]["created_by"] = "u2"
    r = harness.ask("again", chat_id=chat_id, token="t-rm")
    assert r.status_code == 404 and r.json()["error"] == "chat_not_found"
    r = harness.ask("again", chat_id=chat_id, case_id=LAP_CASE)
    assert r.status_code == 409 and r.json()["error"] == "chat_other_case"
    assert harness.client.get(f"/chat/history/{chat_id}", headers={"Authorization": "Bearer t-rm"}).status_code == 404


def test_a_busy_chat_is_refused(harness):
    ratio_turn(harness)
    chat_id = harness.ask("Current ratio?").json()["chat_id"]
    assert harness.store.lock(chat_id, 60)
    r = harness.ask("again", chat_id=chat_id)
    assert r.status_code == 409 and r.json()["error"] == "chat_busy"


def test_too_many_questions(harness, cfg):
    for _ in range(cfg.runtime.limits.turns_per_user_per_minute):
        harness.script(final("Fine.", [], cannot=True))
        assert harness.ask("q").status_code == 200
    r = harness.ask("one more")
    assert r.status_code == 429 and r.json()["error"] == "too_many_questions"


def test_history_routes_list_and_show_turns(harness):
    ratio_turn(harness)
    chat_id = harness.ask("What is the current ratio? PAN ABCDE1234F").json()["chat_id"]
    auth = {"Authorization": "Bearer t-analyst"}
    listed = harness.client.get(f"/chat/history?case_id={CASE}", headers=auth).json()
    assert listed["chats"][0]["chat_id"] == chat_id
    shown = harness.client.get(f"/chat/history/{chat_id}", headers=auth).json()
    turn = shown["turns"][0]
    assert "ABCDE1234F" not in turn["question"] and turn["confidence"] == "high"
    assert turn["cannot_answer"] is False and turn["tools_used"] == ["calculate_ratio"] and turn["rounds"] == 2
    assert turn["sources"][0]["items"][0]["document_id"]                   # a past answer's sources open as a live one's
    assert harness.client.get("/chat/history/c_nope", headers=auth).status_code == 404


def test_invalid_json_gets_one_retry_then_fails(harness):
    harness.script(completion(text="The ratio is fine"), completion(text="still not json"))
    body = harness.ask("Current ratio?").json()
    assert body["confidence"] == "low" and body["answer"] == harness.cfg.runtime.messages.failed
    assert len(harness.model.bodies) == 2 and harness.model.bodies[1]["tool_choice"] == "none"


def test_invalid_json_then_valid_on_retry(harness):
    harness.script(completion(text="no"), final("The case has no DSCR.", [], cannot=True))
    assert harness.ask("DSCR?").json()["confidence"] == "high"


def test_rounds_are_capped_and_the_final_call_has_tools_off(harness, cfg):
    steps = [completion(calls=[("get_financial_lines", {"lines": ["ebitda"], "years": [f"FY20{20 + i}"]})])
             for i in range(cfg.runtime.limits.max_rounds)]
    harness.script(*steps, final("EBITDA was 7.00 cr in FY2026.", ["R1"]))
    body = harness.ask("EBITDA every year?").json()
    last = harness.model.bodies[-1]
    assert last["tool_choice"] == "none" and "No more tools" in last["messages"][-1]["content"]
    assert body["confidence"] in ("medium", "low") and body["rounds"] == cfg.runtime.limits.max_rounds + 1


def test_repeated_calls_force_the_final_answer(harness):
    same = completion(calls=[("get_policy_results", {})])
    harness.script(same, same, same, final("Current ratio meets its norm.", ["R1"]))
    body = harness.ask("Norms?").json()
    assert harness.model.bodies[-1]["tool_choice"] == "none" and body["tools_used"] == ["get_policy_results"]


def test_model_errors_map_to_api_errors(harness):
    harness.script(ModelError("model_out_of_credit", "quota", "x"))
    r = harness.ask("Current ratio?")
    assert r.status_code == 503 and r.json()["error"] == "model_out_of_credit"
    harness.script(ModelError("model_refused", "content_filter", "x"))
    r = harness.ask("Current ratio?")
    body = r.json()               # blocked by the safety filter: a plain refusal, not "please try again"
    assert r.status_code == 200 and body["answer"].startswith("This question cannot be answered here")
    assert body["cannot_answer"] is True and body["confidence"] == "high" and not body.get("warning")


def test_sign_out_mid_turn_is_saved_as_an_error(harness):
    harness.engine.status[f"/api/cases/{CASE}/checklist"] = 401
    harness.script(completion(calls=[("get_document_checklist", {})]))
    r = harness.ask("What is missing?")
    assert r.status_code == 401 and r.json()["error"] == "not_signed_in"
    with sqlite3.connect(harness.store.path) as c:
        assert c.execute("SELECT error FROM messages").fetchall() == [("not_signed_in",)]


def test_every_turn_is_logged_and_identity_numbers_never_stored(harness):
    harness.script(completion(calls=[("get_parties", {})]), final("The director is Meera Iyer.", ["R1"]))
    harness.ask("Who is the director? Her PAN is ABCDE1234F")
    with sqlite3.connect(harness.store.path) as c:
        dump = "\n".join(str(r) for t in ("messages", "tool_calls", "model_calls")
                         for r in c.execute(f"SELECT * FROM {t}").fetchall())
        assert c.execute("SELECT COUNT(*) FROM model_calls").fetchone()[0] == 2
        assert c.execute("SELECT r_id, tool FROM tool_calls").fetchall() == [("R1", "get_parties")]
    assert "ABCDE1234F" not in dump and "t-analyst" not in dump


def test_a_role_without_figures_gets_fewer_tools(harness):
    harness.engine.routes[f"/api/cases/{CASE}"]["created_by"] = "u2"
    harness.script(final("I cannot read figures for your role.", [], cannot=True))
    harness.ask("Revenue?", token="t-rm")
    names = sorted(t["function"]["name"] for t in harness.model.bodies[0]["tools"])
    assert names == ["get_document_checklist", "get_parties"]


def test_replay_mode_answers_only_from_recordings(cfg, engine, store):
    rec = Harness(cfg, engine, store, mode="record")
    ratio_turn(rec)
    first = rec.ask("What is the current ratio?").json()
    rec.close()
    replay = Harness(cfg, engine, store, mode="replay")
    again = replay.ask("What is the current ratio?").json()
    assert again["answer"] == first["answer"] and replay.model.bodies == []
    r = replay.ask("Something never asked")
    assert r.status_code == 503 and r.json()["error"] == "model_unavailable"
    replay.close()


def test_usage_routes(harness):
    ratio_turn(harness)
    harness.ask("What is the current ratio?")
    auth = {"Authorization": "Bearer t-analyst"}
    from datetime import date
    today = date.today().isoformat()
    s = harness.client.get(f"/v1/model-log/summary?from={today}&to={today}&tz=Asia/Kolkata", headers=auth).json()
    assert s["rows"][0]["service"] == "assistant" and s["rows"][0]["calls"] == 2
    c = harness.client.get(f"/v1/model-log/calls?from={today}&to={today}&limit=1", headers=auth).json()
    assert c["total"] == 2 and len(c["rows"]) == 1 and c["rows"][0]["task"] == "agent"
    assert harness.client.get("/v1/model-log/calls", headers={"Authorization": "Bearer t-rm"}).status_code == 403
    assert harness.client.get("/v1/model-log/calls?from=bad", headers=auth).status_code == 400


def test_a_role_without_case_read_gets_403(harness):
    r = harness.ask("hi", token="t-none")
    assert r.status_code == 403 and r.json()["error"] == "no_access"


def test_a_case_lost_between_turns_hides_its_history(harness):
    ratio_turn(harness)
    chat_id = harness.ask("Current ratio?").json()["chat_id"]
    harness.engine.status[f"/api/cases/{CASE}"] = 404
    r = harness.client.get(f"/chat/history/{chat_id}", headers={"Authorization": "Bearer t-analyst"})
    assert r.status_code == 404 and r.json()["error"] == "case_not_found"
    assert harness.ask("again", chat_id=chat_id).status_code == 404


def test_the_model_never_sees_an_identity_number_from_the_question(harness):
    harness.script(final("I cannot share that.", [], cannot=True))
    harness.ask("is abcde 1234 f the PAN, and 2345 6789 0123 the Aadhaar?")
    sent = json.dumps(harness.model.bodies)
    assert "abcde 1234 f" not in sent.lower() and "2345 6789 0123" not in sent


def test_the_lock_is_released_after_a_sign_out(harness):
    harness.engine.status[f"/api/cases/{CASE}/checklist"] = 401
    harness.script(completion(calls=[("get_document_checklist", {})]))
    harness.ask("What is missing?")
    with sqlite3.connect(harness.store.path) as c:
        assert c.execute("SELECT busy_until FROM chats").fetchone()[0] is None


def test_history_pages_and_never_shows_tool_data(harness):
    ids = []
    for i in range(3):
        harness.script(completion(calls=[("get_policy_results", {})]), final(f"Answer {i}.", ["R1"], cannot=True))
        ids.append(harness.ask(f"Question {i}").json()["chat_id"])
    auth = {"Authorization": "Bearer t-analyst"}
    first = harness.client.get(f"/chat/history?case_id={CASE}&limit=2", headers=auth).json()["chats"]
    assert [c["chat_id"] for c in first] == ids[:0:-1]
    rest = harness.client.get(f"/chat/history?case_id={CASE}&limit=2&before={first[-1]['last_at']}", headers=auth).json()
    assert [c["chat_id"] for c in rest["chats"]] == [ids[0]]
    shown = harness.client.get(f"/chat/history/{ids[0]}", headers=auth).json()
    dumped = json.dumps(shown)
    assert "norms" not in dumped and "input_json" not in dumped and "result_json" not in dumped


def test_ratio_years_carry_their_basis(harness):
    harness.engine.routes[f"/api/cases/{CASE}/spread"]["columns"][1]["basis"] = "provisional"
    harness.script(completion(calls=[("calculate_ratio", {"ratio": "current ratio"})]), final("1.34 in FY2026.", ["R1"]))
    harness.ask("Current ratio?")
    tool = json.loads([m for m in harness.model.bodies[1]["messages"] if m["role"] == "tool"][0]["content"])
    assert tool["years"]["FY2025"]["basis"] == "provisional" and tool["years"]["FY2026"]["basis"] == "audited"

"""The limits of one question (tool calls, tokens) and its trace (24 Dec call): a limit reached still gives an answer
made from the results already collected, and every question's steps can be read back in order."""

import dataclasses
import json
import shutil
import sqlite3

import pytest

from assistant import agent, cli, config
from assistant.config import ConfigError
from assistant.store import MIGRATIONS, Store, _statements

from .conftest import CONFIG, Harness
from .fakes import CASE, completion, final


def with_limits(cfg, **limits):
    runtime = cfg.runtime.model_copy(update={"limits": cfg.runtime.limits.model_copy(update=limits)})
    return dataclasses.replace(cfg, runtime=runtime)


def with_trace(cfg, **trace):
    runtime = cfg.runtime.model_copy(update={"trace": cfg.runtime.trace.model_copy(update=trace)})
    return dataclasses.replace(cfg, runtime=runtime)


@pytest.fixture
def make(engine, store):
    made = []

    def _make(cfg):
        h = Harness(cfg, engine, store)
        made.append(h)
        return h
    yield _make
    for h in made:
        h.close()


def trace_of(store, reply):
    return store.trace(reply.json()["message_id"])["trace"]


# --- the shipped limits ---------------------------------------------------------------------------------------------

def test_the_shipped_limits_are_five_tool_calls_and_ten_thousand_tokens(cfg):
    assert cfg.runtime.limits.max_tool_calls == 5 and cfg.runtime.limits.max_tokens_per_question == 10000
    assert cfg.runtime.trace.keep_messages is True


@pytest.mark.parametrize("line, words", [
    ("max_tool_calls: 5", "max_tool_calls: 11"),
    ("max_tool_calls: 5", "max_tool_calls: 0"),
    ("max_tokens_per_question: 10000", "max_tokens_per_question: 1000"),
])
def test_a_limit_out_of_range_is_refused(tmp_path, line, words):
    folder = tmp_path / "config"
    shutil.copytree(CONFIG, folder)
    path = folder / "runtime.yaml"
    path.write_text(path.read_text().replace(line, words))
    with pytest.raises(ConfigError, match="runtime.yaml"):
        config.load(folder)


# --- the tool-call limit ---------------------------------------------------------------------------------------------

def test_using_up_the_tool_calls_turns_the_tools_off_and_answers_from_their_results(cfg, make, store):
    h = make(with_limits(cfg, max_tool_calls=2))
    h.script(completion(calls=[("get_parties", {}), ("get_cross_check_results", {})]),
             final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    r = h.ask("Who are the directors, and are any checks open?")
    assert r.status_code == 200 and "Meera Iyer" in r.json()["answer"]
    second = h.model.bodies[1]
    assert second["tool_choice"] == "none" and agent.FINAL_NUDGE in second["messages"][-1]["content"]
    t = trace_of(store, r)
    assert t["stopped_by"] == "tool_limit" and t["totals"]["tool_calls"] == 2
    assert [s["kind"] for s in t["steps"]] == ["model", "tools", "stop", "model"]
    # Exactly the allowed calls ran and none was refused: nothing was held back, so no "may be incomplete" note.
    assert cfg.runtime.notes.limit not in (r.json().get("notes") or [])


def test_a_call_past_the_tool_limit_is_refused_and_the_answer_says_it_may_be_incomplete(cfg, make, store):
    h = make(with_limits(cfg, max_tool_calls=1))
    h.script(completion(calls=[("get_parties", {}), ("get_cross_check_results", {})]),
             final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    r = h.ask("Who are the directors, and are any checks open?")
    assert r.status_code == 200
    t = trace_of(store, r)
    calls = next(s for s in t["steps"] if s["kind"] == "tools")["calls"]
    assert [c["status"] for c in calls] == ["ok", "refused"] and calls[1]["reason"] == "call limit reached"
    assert t["stopped_by"] == "tool_limit"
    assert cfg.runtime.notes.limit in r.json()["notes"]


# --- the token budget ------------------------------------------------------------------------------------------------

def test_the_token_budget_turns_the_tools_off_before_the_call_that_would_pass_it(cfg, make, store):
    # Each scripted call reports 1,000 input and 50 output tokens. After the first (1,050 spent), the next one is
    # estimated at 1,000 + what the tool results add + 400 for its reply: past a 2,000 budget.
    h = make(with_limits(cfg, max_tokens_per_question=2000))
    h.script(completion(calls=[("get_parties", {})]), final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    r = h.ask("Who are the directors?")
    assert r.status_code == 200 and r.json()["answer"]
    assert h.model.bodies[1]["tool_choice"] == "none"
    t = trace_of(store, r)
    stop = next(s for s in t["steps"] if s["kind"] == "stop")
    assert t["stopped_by"] == "token_limit" and stop["tokens_spent"] == 1050 and stop["next_call_estimate"] > 950
    assert t["totals"]["tokens"]["total"] == 2100            # the final call is always made
    assert cfg.runtime.notes.limit in r.json()["notes"]


def test_within_the_budget_nothing_is_stopped(harness, store):
    harness.script(completion(calls=[("get_parties", {})]), final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    r = harness.ask("Who are the directors?")
    t = trace_of(store, r)
    assert t["stopped_by"] is None and harness.model.bodies[1]["tool_choice"] == "auto"
    assert t["totals"] == {"model_calls": 2, "tool_calls": 1, "rounds": 1,
                           "tokens": {"input": 2000, "cached": 800, "output": 100, "total": 2100}}


def test_the_next_call_estimate_counts_characters_when_no_token_count_came_back():
    messages = [{"role": "user", "content": "x" * 4000}, {"role": "tool", "content": "y" * 800}]
    assert agent.next_call_estimate(messages, 1, None) == 1000 + 200 + agent.REPLY_ROOM
    assert agent.next_call_estimate(messages, 1, 1500) == 1500 + 200 + agent.REPLY_ROOM


# --- the trace ---------------------------------------------------------------------------------------------------------

def test_the_trace_keeps_each_step_in_order_with_what_the_model_was_sent(harness, store):
    harness.script(completion(calls=[("get_parties", {"role": "director"})]),
                   final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    r = harness.ask("Who are the directors?")
    t = trace_of(store, r)
    first, tools, second = t["steps"]
    assert (first["kind"], first["round"], first["tools"], first["source"]) == ("model", 1, "on", "live")
    assert first["returned"] == {"kind": "tools", "tool_calls": [{"name": "get_parties", "arguments": {"role": "director"}}]}
    roles = [m["role"] for m in first["sent"]]
    assert roles[:2] == ["system", "system"] and roles[-1] == "user"
    assert "config/prompts/agent.md" in first["sent"][0]["content"]          # the instructions are named, not copied
    assert first["sent"][1]["content"].startswith("Case card") and first["sent"][-1]["content"].startswith("Who are")
    assert tools["calls"][0]["tool"] == "get_parties" and tools["calls"][0]["input"] == {"role": "director"}
    assert [m["role"] for m in second["sent"]] == ["assistant", "tool"]       # only what was added since
    assert second["returned"]["kind"] == "answer" and t["check"]["confidence"] == r.json()["confidence"]
    assert t["limits"] == {"max_tool_calls": 5, "max_rounds": 4, "max_tokens_per_question": 10000}


def test_without_keep_messages_only_the_steps_are_kept(cfg, make, store):
    h = make(with_trace(cfg, keep_messages=False))
    h.script(completion(calls=[("get_parties", {})]), final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    t = trace_of(store, h.ask("Who are the directors?"))
    model_steps = [s for s in t["steps"] if s["kind"] == "model"]
    assert all("sent" not in s and s["sent_count"] > 0 for s in model_steps)


def test_a_reply_that_is_not_the_json_shape_shows_in_the_trace(harness, store):
    harness.script(completion(text="Meera Iyer"), final("The director is Meera Iyer.", []))
    t = trace_of(store, harness.ask("Who is the director?"))
    assert [s["returned"]["kind"] for s in t["steps"]] == ["not_json", "answer"]


def test_the_trace_api_shows_the_question_to_the_user_who_asked_only(harness, store):
    harness.script(completion(calls=[("get_parties", {})]), final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    mid = harness.ask("Who are the directors?").json()["message_id"]
    mine = harness.client.get(f"/chat/trace/{mid}", headers={"Authorization": "Bearer t-analyst"})
    assert mine.status_code == 200
    body = mine.json()
    assert body["question"] == "Who are the directors?" and body["case_id"] == CASE and "user_id" not in body
    assert body["trace"]["steps"][1]["kind"] == "tools" and body["tool_results"][0]["result"]["status"] == "ok"
    other = harness.client.get(f"/chat/trace/{mid}", headers={"Authorization": "Bearer t-rm"})
    assert other.status_code == 404 and other.json()["error"] == "message_not_found"
    unknown = harness.client.get("/chat/trace/m_nope", headers={"Authorization": "Bearer t-analyst"})
    assert unknown.status_code == 404


def test_a_question_refused_before_any_model_call_has_an_empty_trace(harness, store):
    r = harness.ask("Compare this case with BBG-2026-000999.")
    t = trace_of(store, r)
    assert t["steps"] == [] and t["totals"]["model_calls"] == 0


def test_traces_are_append_only(harness, store):
    harness.script(final("The director is Meera Iyer.", []))
    mid = harness.ask("Who is the director?").json()["message_id"]
    with sqlite3.connect(store.path) as c, pytest.raises(sqlite3.DatabaseError, match="append-only"):
        c.execute("UPDATE traces SET trace_json = '{}' WHERE message_id = ?", (mid,))


def test_a_store_from_before_traces_gains_the_table_and_shows_old_questions_without_one(tmp_path):
    folder = tmp_path / "old"
    folder.mkdir()
    with sqlite3.connect(folder / "assistant.db") as c:
        for statement in _statements(MIGRATIONS[0]):
            c.execute(statement)
        c.execute("PRAGMA user_version = 1")
        c.execute("INSERT INTO chats VALUES ('c1', ?, 'u1', 'bbg', '2026-12-01T00:00:00+00:00', "
                  "'2026-12-01T00:00:00+00:00', NULL)", (CASE,))
        c.execute("INSERT INTO messages VALUES ('m1', 'c1', 1, 'q', '{\"answer\": \"a\"}', 'high', NULL, "
                  "'2026-12-01T00:00:00+00:00', 5)")
    s = Store(folder)
    assert s.migrated == len(MIGRATIONS) - 1
    old = s.trace("m1")
    assert old["trace"] is None and old["answer"] == "a" and old["case_id"] == CASE


# --- the command line ------------------------------------------------------------------------------------------------

def test_the_command_line_prints_a_trace_and_lists_the_latest(harness, store, monkeypatch, capsys):
    harness.script(completion(calls=[("get_parties", {})]), final("The directors are Meera Iyer and Arjun Rao.", ["R1"]))
    mid = harness.ask("Who are the directors?").json()["message_id"]
    monkeypatch.setenv("ASSISTANT_DATA_DIR", str(store.folder))
    assert cli.main(["trace", mid]) == 0
    text = capsys.readouterr().out
    assert mid in text and "1 tool call(s)" in text and "get_parties" in text and "stopped by: -" in text
    assert cli.main(["trace", mid, "--messages"]) == 0
    assert "sent user: Who are the directors?" in capsys.readouterr().out
    assert cli.main(["trace", mid, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["trace"]["totals"]["tool_calls"] == 1
    assert cli.main(["trace", "--last", "5", "--case", CASE]) == 0
    assert mid in capsys.readouterr().out
    assert cli.main(["trace", "m_nope"]) == 1 and cli.main(["trace"]) == 1


def test_the_command_line_says_when_a_question_has_no_trace(tmp_path):
    found = {"message_id": "m1", "case_id": CASE, "asked_at": "2026-12-01", "ms": 5, "question": "q", "answer": "a",
             "confidence": "high", "trace": None, "tool_results": []}
    assert "before traces were kept" in "\n".join(cli.trace_lines(found))


# --- review fixes ----------------------------------------------------------------------------------------------------

def test_an_identity_number_the_model_writes_is_masked_in_the_trace(harness, store):
    harness.script(completion(calls=[("get_parties", {"role": "ABCPE1234F"})]),
                   final("The director's PAN is ABCPE1234F.", ["R1"]))
    t = trace_of(store, harness.ask("Who is the director?"))
    text = json.dumps(t["steps"][0]["returned"]) + t["steps"][-1]["returned"]["text"]
    assert "ABCPE1234F" not in text and "1234F" in text


async def test_a_norm_input_that_is_not_a_number_is_left_out(cfg, engine):
    from .test_tools import call, make_runner
    pol = engine.routes[f"/api/cases/{CASE}/policy"]
    for n in pol["norms"]:
        if n["id"] == "interest-coverage":
            n["inputs"] = [{"label": "Finance costs", "value": 71_676_000.0}, {"label": "Note", "value": "see D13"},
                           {"label": "Flag", "value": True}]
    out = await call(await make_runner(cfg, engine), "calculate_ratio", {"ratio": "interest coverage"})
    assert out["status"] == "ok" and set(next(iter(out["years"].values()))["figures"]) == {"Finance costs"}


def test_a_trace_with_a_value_json_cannot_write_is_still_saved(store):
    store.create_chat("c1", CASE, "u1", "bbg")
    store.save_turn(chat_id="c1", message_id="m1", question="q", reply={"answer": "a"}, confidence="high",
                    error=None, ms=1, tool_calls=[], model_calls=[], trace={"steps": [{"odd": {1, 2}}]})
    assert store.trace("m1")["trace"]["steps"][0]["odd"].startswith("{")

from pathlib import Path

import httpx
from pydantic_ai.messages import ModelRequest, ModelResponse, SystemPromptPart, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from copilot.config import ToolParam, load_dir
from copilot.identity import Principal
from copilot.runner import handle_turn
from copilot.store import Store
from copilot.tools import ToolCaller

CFG = load_dir(Path(__file__).resolve().parent.parent / "config")
ANALYST = Principal("u1", "analyst", frozenset({"case.read", "data.read"}), "t")
UC = "explain_rejections"
ROWS = [{"document": "Bank statement", "status": "Rejected", "reason": "Pages are blurred", "rule": "QUAL-02"}]
ANSWER = {"text": "One document was rejected.", "rows": [{"document": "bank statement", "status": "rejected", "reason": "pages are blurred", "rule": "qual-02"}]}
NOW = lambda: "2026-10-28T10:00:00"  # noqa: E731


def _told(p) -> bool:
    """An instruction part: a system part, or one the test model is given framed as one (`<system>`)."""
    return isinstance(p, SystemPromptPart) or (isinstance(p, UserPromptPart) and str(p.content).startswith("<system>"))


def kinds(messages):
    """What each part of a request is, in order: call, result, told (instructions), asked (the user), answered."""
    names = {ToolCallPart: "call", ToolReturnPart: "result", TextPart: "answered"}
    return ["told" if _told(p) else "asked" if isinstance(p, UserPromptPart) else names.get(type(p), type(p).__name__)
            for m in messages for p in m.parts]


def system_text(messages):
    """Everything the model is instructed with in a request: the role and the use case's instructions."""
    return "\n".join([m.instructions for m in messages if isinstance(m, ModelRequest) and m.instructions]
                     + [str(p.content) for m in messages if isinstance(m, ModelRequest) for p in m.parts if _told(p)])


def router(answer=None):
    ans = answer or {"use_case": UC, "confidence": 0.9}
    return FunctionModel(lambda m, i: ModelResponse(parts=[ToolCallPart("final_result", ans)]))


def runner(script):
    """script(n_tool_returns) -> list of parts"""
    def fn(messages, info):
        n = sum(isinstance(p, ToolReturnPart) for m in messages for p in m.parts)
        return ModelResponse(parts=script(n))
    return FunctionModel(fn)


def host(status=200, body=ROWS, hits=None):
    def h(req):
        if hits is not None:
            hits.append(req.url.path)
        return httpx.Response(status, json=body)
    return ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(h)), now=NOW)


def with_steps(n):
    """The use case gets a second tool (a clone) so a turn can make two different calls."""
    clone = CFG.tool("get_rejection_reasons").model_copy(update={"name": "get_rejection_reasons_again"})
    uc = CFG.use_case(UC).model_copy(update={"max_steps": n, "tools": ["get_rejection_reasons", clone.name]})
    return CFG.model_copy(update={"registry": CFG.registry.model_copy(update={"use_cases": [uc]}),
                                  "tools": CFG.tools.model_copy(update={"tools": [*CFG.tools.tools, clone]})})


def needing_an_argument():
    """explain_rejections with a tool that takes a value the model chooses: the model must make the lookup itself."""
    spec = CFG.tool("get_rejection_reasons")
    spec = spec.model_copy(update={"params": {**spec.params, "status": ToolParam(description="Which status to list", required=False)}})
    return CFG.model_copy(update={"tools": CFG.tools.model_copy(update={"tools": [spec if t.name == spec.name else t for t in CFG.tools.tools]})})


async def turn(runner_model, caller, *, cfg=CFG, router_model=None, store=None, session=None, msg="why rejected?", ctx=None):
    store = store or Store(":memory:")
    session = session or store.create_session("u1", NOW(), ctx if ctx is not None else {"case_id": "1042"})
    res = await handle_turn(cfg, router_model=router_model or router(), runner_model=runner_model, caller=caller,
                            store=store, principal=ANALYST, session=session, message=msg, now=NOW)
    return res, store, session


GOOD = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})] if n == 0 else [ToolCallPart("final_result", ANSWER)])


async def test_grounded_answer_with_sources_trace_and_state():
    hits = []
    res, store, s = await turn(GOOD, host(hits=hits))
    assert res.terminal == "answer" and res.rows == ANSWER["rows"] and res.columns == ["document", "status", "reason", "rule"]
    assert res.sources == [{"tool": "get_rejection_reasons", "fetched_at": NOW()}]
    assert hits == ["/api/cases/1042/rejections"]
    events = [t["event"] for t in store.read_trace(s.session_id)]
    assert events == ["route", "tool_call", "terminal"]
    msgs = store.messages(s.session_id, "u1")
    assert [(m.role, m.terminal) for m in msgs] == [("user", None), ("assistant", "answer")] and msgs[1].payload["rows"]
    got = store.load(s.session_id, "u1")
    assert got.active_use_case == UC and got.resolved_slots == {"case_id": "1042"} and got.last_results[0]["tool"] == "get_rejection_reasons"


async def test_repeated_call_is_blocked_and_host_called_once():
    hits = []
    again = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})] if n < 3 else [ToolCallPart("final_result", ANSWER)])
    res, store, s = await turn(again, host(hits=hits), cfg=needing_an_argument())
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.repeat_call in res.text and "get_rejection_reasons" in res.text
    assert len(hits) == 1
    assert any(t["detail"].get("reason") == "repeat_call" for t in store.read_trace(s.session_id))


async def test_a_call_repeated_once_is_handed_the_same_answer_and_the_turn_still_answers():
    hits = []
    once_more = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})] if n < 2 else [ToolCallPart("final_result", ANSWER)])
    res, store, s = await turn(once_more, host(hits=hits), cfg=needing_an_argument())
    assert res.terminal == "answer" and len(hits) == 1
    assert [(t["detail"]["tool"], t["detail"]["error"]) for t in store.read_trace(s.session_id) if t["event"] == "tool_call"] == [
        ("get_rejection_reasons", None), ("get_rejection_reasons", "REPEATED")]


async def test_step_limit_ends_the_turn():
    hits = []
    two = runner(lambda n: [ToolCallPart("get_rejection_reasons_again", {})] if n == 0 else [ToolCallPart("get_rejection_reasons", {})])
    res, *_ = await turn(two, host(hits=hits), cfg=with_steps(1))
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.step_limit in res.text and len(hits) == 1


async def test_forbidden_from_host_is_cannot_do_with_forbidden_message():
    res, *_ = await turn(GOOD, host(403, {}))
    assert (res.terminal, res.text) == ("cannot_do", CFG.runtime.messages.forbidden)


async def test_answer_without_any_lookup_is_refused():
    direct = runner(lambda n: [ToolCallPart("final_result", ANSWER)])
    res, *_ = await turn(direct, host(), cfg=needing_an_argument())
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.no_data in res.text


async def test_a_lookup_that_needs_nothing_from_the_model_is_made_before_it_and_given_ahead_of_the_question():
    seen, hits = [], []

    def fn(messages, info):
        seen.append(messages)
        return ModelResponse(parts=[ToolCallPart("final_result", ANSWER)])

    res, _, s = await turn(FunctionModel(fn), host(hits=hits))
    assert res.terminal == "answer" and hits == ["/api/cases/1042/rejections"] and len(seen) == 1  # one model call
    parts = [p for m in seen[0] for p in m.parts]
    assert kinds(seen[0]) == ["call", "result", "told", "asked"]
    assert [(p.tool_name, p.tool_call_id) for p in parts[:2]] == [("get_rejection_reasons", "lookup_1")] * 2
    assert parts[3].content == "why rejected?" and parts[1].content["data"]["rows"] == ROWS  # the tool's answer, as given
    assert CFG.prompts[CFG.use_case(UC).prompt].strip()[:80] in str(parts[2].content)  # the use case's own instructions
    assert res.sources == [{"tool": "get_rejection_reasons", "fetched_at": NOW()}]


async def test_a_model_given_the_lookup_that_asks_for_it_again_ends_the_turn_without_a_second_host_call():
    hits = []
    asks = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})])  # it has no such tool: it was looked up for it
    res, store, s = await turn(asks, host(hits=hits))
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.repeat_call in res.text and len(hits) == 1


async def test_an_answer_in_the_wrong_shape_is_not_taken_for_a_repeated_lookup():
    import pytest
    from pydantic_ai.exceptions import UnexpectedModelBehavior

    shapeless = runner(lambda n: [ToolCallPart("final_result", {"rows": "not a list"})])
    with pytest.raises(UnexpectedModelBehavior):
        await turn(shapeless, host())


async def test_a_lookup_that_fails_ends_the_turn_without_asking_the_model():
    def never(messages, info):
        raise AssertionError("runner called")

    res, *_ = await turn(FunctionModel(never), host(403, {}))
    assert (res.terminal, res.text) == ("cannot_do", CFG.runtime.messages.forbidden)
    res, *_ = await turn(FunctionModel(never), host(503, {}))
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.unavailable in res.text


def with_history(turns, limit=None):
    session = CFG.runtime.session.model_copy(update={"history_turns": turns, **({"history_token_limit": limit} if limit else {})})
    return CFG.model_copy(update={"runtime": CFG.runtime.model_copy(update={"session": session})})


def asked(fn_seen):
    """The user's words in each request the model was sent, in order."""
    return [[p.content for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, UserPromptPart) and not _told(p)]
            for messages in fn_seen]


async def test_earlier_turns_come_after_the_lookup_and_before_the_question():
    seen = []

    def fn(messages, info):
        seen.append(messages)
        return ModelResponse(parts=[ToolCallPart("final_result", ANSWER)])

    cfg = with_history(6)
    _, store, s = await turn(FunctionModel(fn), host(), cfg=cfg, msg="why rejected?")
    await turn(FunctionModel(fn), host(), cfg=cfg, store=store, session=s, msg="and which rule?")
    assert asked(seen) == [["why rejected?"], ["why rejected?", "and which rule?"]]
    first, second = ([p for m in messages for p in m.parts] for messages in seen)
    # The lookup first, then the earlier question and its answer, then the use case's instructions and the new question.
    assert kinds(seen[1]) == ["call", "result", "asked", "answered", "told", "asked"]
    assert second[3].content.startswith(ANSWER["text"])
    # The lookup starts both requests unchanged: the provider can reuse that start.
    assert [(type(p), getattr(p, "content", None)) for p in second[:2]] == [(type(p), getattr(p, "content", None)) for p in first[:2]]


async def test_no_earlier_turns_are_sent_when_none_are_configured_and_the_oldest_go_past_the_limit():
    seen = []

    def fn(messages, info):
        seen.append(messages)
        return ModelResponse(parts=[ToolCallPart("final_result", ANSWER)])

    one, *_ = await turn(FunctionModel(fn), host(), msg="second?")
    one_turn = -(-(len("second?") + len(one.text)) // 4)  # the limit, in tokens, that one earlier turn fits under
    for cfg, want in ((with_history(0), ["third?"]), (with_history(1), ["second?", "third?"]),
                      (with_history(6, limit=one_turn), ["second?", "third?"])):
        seen.clear()
        _, store, s = await turn(FunctionModel(fn), host(), cfg=cfg, msg="first?")
        await turn(FunctionModel(fn), host(), cfg=cfg, store=store, session=s, msg="second?")
        await turn(FunctionModel(fn), host(), cfg=cfg, store=store, session=s, msg="third?")
        assert asked(seen)[-1] == want, cfg.runtime.session


async def test_table_cell_not_in_tool_results_is_refused_unless_switched_off():
    bad = {"text": "x", "rows": [{"document": "bank statement", "status": "rejected", "reason": "forged signature", "rule": "qual-02"}]}
    liar = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})] if n == 0 else [ToolCallPart("final_result", bad)])
    res, *_ = await turn(liar, host())
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.ungrounded in res.text and res.rows == []
    off = CFG.model_copy(update={"runtime": CFG.runtime.model_copy(update={"guards": CFG.runtime.guards.model_copy(update={"ground_table_cells": False})})})
    assert (await turn(liar, host(), cfg=off))[0].terminal == "answer"


async def test_no_open_case_asks_then_next_message_completes():
    store = Store(":memory:")
    res1, _, s = await turn(GOOD, host(), store=store, ctx={})
    assert (res1.terminal, res1.text) == ("ask_user", "Which case do you mean?")
    s = store.load(s.session_id, "u1")
    assert s.pending_slot == "case_id"
    hits = []
    res2, *_ = await turn(GOOD, host(hits=hits), store=store, session=s, msg="1042")
    assert res2.terminal == "answer" and hits == ["/api/cases/1042/rejections"]
    assert store.load(s.session_id, "u1").pending_slot is None


async def test_decline_low_confidence_and_other_case_are_terminal_without_tools():
    def never(messages, info):
        raise AssertionError("runner called")

    hits = []
    for answer, terminal, text in [
        ({"use_case": None, "confidence": 0.9}, "cannot_do", CFG.runtime.messages.decline),
        ({"use_case": UC, "confidence": 0.2}, "ask_user", CFG.runtime.messages.clarify),
    ]:
        res, *_ = await turn(FunctionModel(never), host(hits=hits), router_model=router(answer))
        assert (res.terminal, res.text) == (terminal, text)
    res, *_ = await turn(FunctionModel(never), host(hits=hits), router_model=router({"use_case": UC, "confidence": 0.9, "slots": {"case_id": "2000"}}))
    assert res.terminal == "cannot_do" and "2000" in res.text and hits == []


async def test_an_unclear_question_with_a_document_chosen_is_answered_from_that_document_and_asked_without_one():
    unclear = router({"use_case": UC, "confidence": 0.35})
    content = {"document": "Bank statement", "fields": [{"label": "Account holder", "value": "Kestrel Tools", "page": 1, "status": "confirmed"}]}
    said = {"text": "This is the bank statement of Kestrel Tools (page 1).", "rows": []}
    reader = runner(lambda n: [ToolCallPart("get_document_content", {})] if n == 0 else [ToolCallPart("final_result", said)])
    hits = []
    res, *_ = await turn(reader, host(body=content, hits=hits), router_model=unclear, msg="expalaun this documents",
                         ctx={"case_id": "1042", "document_id": "DOC-7"})
    assert (res.terminal, res.use_case, res.text) == ("answer", "ask_document", said["text"])
    assert hits == ["/api/cases/1042/documents/DOC-7/content"]

    def never(messages, info):
        raise AssertionError("runner called")

    res, *_ = await turn(FunctionModel(never), host(hits=hits), router_model=unclear, msg="expalaun this documents")
    assert (res.terminal, res.text) == ("ask_user", CFG.runtime.messages.clarify) and len(hits) == 1


async def test_the_runner_prompt_does_not_name_the_open_case():
    seen = []

    def fn(messages, info):
        seen.append(system_text(messages))
        n = sum(isinstance(p, ToolReturnPart) for m in messages for p in m.parts)
        return ModelResponse(parts=[ToolCallPart("get_rejection_reasons", {})] if n == 0 else [ToolCallPart("final_result", ANSWER)])

    await turn(FunctionModel(fn), host(), ctx={"case_id": "BBG-2026-000321"})
    assert "BBG-2026-000321" not in seen[0]


async def test_empty_result_gets_the_configured_message_not_the_models_draft():
    uc = CFG.use_case(UC).model_copy(update={"empty_message": "Nothing to ask for."})
    cfg = CFG.model_copy(update={"registry": CFG.registry.model_copy(update={"use_cases": [uc]})})
    invented = {"text": "Subject: please send your documents", "rows": []}
    model = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})] if n == 0 else [ToolCallPart("final_result", invented)])
    res, *_ = await turn(model, host(body=[]), cfg=cfg)
    assert (res.terminal, res.text) == ("answer", "Nothing to ask for.")
    # With rows the model's text stands, with the key figures under it
    res, *_ = await turn(GOOD, host(), cfg=cfg)
    assert res.text.startswith(ANSWER["text"] + "\n\n- Documents needing attention: **")


async def test_a_cell_copied_exactly_is_grounded_even_when_json_would_escape_it():
    quoted = 'The file type "application/pdf" could not be recognised.\nPath C:\\scans'
    rows = [{**ROWS[0], "reason": quoted}]
    copy = {"text": "One.", "rows": [{"document": "bank statement", "status": "rejected", "reason": quoted, "rule": "qual-02"}]}
    model = runner(lambda n: [ToolCallPart("get_rejection_reasons", {})] if n == 0 else [ToolCallPart("final_result", copy)])
    res, *_ = await turn(model, host(body=rows))
    assert res.terminal == "answer" and res.rows[0]["reason"] == quoted


def test_a_number_the_tools_did_not_return_is_caught():
    from copilot.runner import _ungrounded_numbers
    evidence = "fy 2024-25 (audited) 1.31x +0.05x 2 of 2 1,234.5"
    assert not _ungrounded_numbers("The quick ratio rose by **+0.05x** to 1.31x in FY 2024-25; 2 of 2 years.", evidence)
    assert not _ungrounded_numbers("Revenue was 1234.5 cr.", evidence)  # a thousands separator is not a different number
    assert _ungrounded_numbers("The quick ratio rose by 3.8%.", evidence)


def test_key_figures_are_written_from_the_tool_summary_not_by_the_model():
    from copilot.runner import _metric_lines
    ratio = CFG.use_case("calculate_ratio")
    summary = {"years_worked_out": "2 of 2", "change": "+0.05x", "change_percent": "+3.1%",
               "input_changes": ["Current assets +2.0%", "Inventories unchanged"]}
    assert _metric_lines(ratio, [{"results": [], "summary": summary}]) == [
        "- Change: **+0.05x** (**+3.1%**)",
        "- Years worked out: **2 of 2**",
        "- What moved: **Current assets +2.0%**, **Inventories unchanged**",
    ]
    # A single year has no change: the line is left out rather than shown empty.
    assert _metric_lines(ratio, [{"summary": {"years_worked_out": "1 of 2"}}]) == ["- Years worked out: **1 of 2**"]
    rejections = CFG.use_case("explain_rejections")
    assert _metric_lines(rejections, [{"rows": [], "summary": {"total": 2, "by_status": {"held for review": 1, "rejected": 1}}}]) == [
        "- Documents needing attention: **2**",
        "- By status: **1** held for review, **1** rejected",
    ]
    assert _metric_lines(rejections, [[]]) == []  # nothing returned: no figures


def test_figures_called_by_another_measures_name_are_refused():
    from copilot.runner import _misnamed
    roe = [{"results": [], "summary": {"names": ["return on equity", "ROE"]}}]
    assert not _misnamed("Return on equity fell to 23.8%.", roe)
    assert not _misnamed("ROE fell to 23.8%.", roe)
    assert _misnamed("Return on capital employed is 23.8%.", roe)
    assert not _misnamed("Two files were rejected.", [{"rows": [], "summary": {"total": 2}}])  # no names: nothing to check


DRAFT_UC = "draft_email_from_answer"


def drafting(text, seen=None):
    def fn(messages, info):
        if seen is not None:
            seen.append(system_text(messages))
        return ModelResponse(parts=[ToolCallPart("final_result", {"text": text})])
    return FunctionModel(fn)


async def test_a_draft_from_the_answer_needs_an_answer_first():
    res, _, _ = await turn(drafting("Draft - not sent\nSubject: x\n\nHello"), host(), router_model=router({"use_case": DRAFT_UC, "confidence": 0.9}),
                           msg="Draft an email from this answer")
    assert res.terminal == "cannot_do" and res.text == CFG.runtime.messages.no_answer


async def test_a_draft_is_written_from_the_previous_answer_and_can_be_sent():
    _, store, s = await turn(GOOD, host())
    seen = []
    draft = "Draft - not sent\nSubject: The bank statement\n\nDear [Name],\n\nThe pages of the bank statement are blurred. Please send a clear copy by [Date].\n\nRegards,\n[Your name]"
    hits = []
    res, store, s = await turn(drafting(draft, seen), host(hits=hits), router_model=router({"use_case": DRAFT_UC, "confidence": 0.9}),
                               store=store, session=s, msg="Draft an email from this answer")
    assert res.terminal == "answer" and res.format == "draft" and res.text == draft and hits == []  # no tool: the answer is the source
    assert "The answer to write from:\nOne document was rejected." in seen[0] and "reason: pages are blurred" in seen[0]
    assert res.sources == [{"tool": "get_rejection_reasons", "fetched_at": NOW()}] and res.follow_ups == ["Send it"]
    assert s.pending_action["use_case"] == "send_followup_email" and "[Name]" in s.pending_action["fields"]["body"]


async def test_a_draft_may_not_bring_in_a_figure_the_answer_did_not_give():
    _, store, s = await turn(GOOD, host())
    res, _, _ = await turn(drafting("Draft - not sent\nSubject: x\n\nDear [Name],\n\nYour limit is 45 lakh."), host(),
                           router_model=router({"use_case": DRAFT_UC, "confidence": 0.9}), store=store, session=s,
                           msg="Draft an email from this answer")
    assert res.terminal == "cannot_do" and CFG.runtime.messages.reasons.ungrounded in res.text


async def test_a_trend_table_is_shown_as_the_tool_laid_it_out_under_the_columns_it_fills():
    # The model writes the sentence only: a row it returns is not shown, and the columns a bank statement's months do
    # not fill (a statement's years) are left out.
    body = {"months": {"rows": [{"label": "Apr 2025", "credits": 1_235_000, "debits": 1_120_000, "closing_balance": 456_000,
                                 "credit_count": 12, "debit_count": 30, "closing_date": "2025-04-30", "closing_page": 3,
                                 "returned_cheques": None, "status": "not_confirmed"}]}}
    said = {"text": "Credits were 12.35 lakh in Apr 2025; those figures are not confirmed.", "rows": [{"month": "made up"}]}
    model = runner(lambda n: [ToolCallPart("get_document_trend", {})] if n == 0 else [ToolCallPart("final_result", said)])
    res, _, _ = await turn(model, host(body=body), router_model=router({"use_case": "document_trend", "confidence": 0.9}),
                           ctx={"case_id": "1042", "document_id": "D-1"}, msg="how did the credits move?")
    assert res.terminal == "answer" and res.use_case == "document_trend"
    assert res.columns == ["month", "credits", "debits", "closing_balance", "working", "page", "status"]
    assert res.rows == [{"month": "Apr 2025", "credits": "12.35 lakh", "debits": "11.20 lakh", "closing_balance": "4.56 lakh",
                         "working": "12 credits and 30 debits added up; closing balance as printed on 2025-04-30",
                         "page": "3", "status": "not confirmed"}]
    assert res.text.startswith(said["text"]) and "- Period: **Apr 2025**" in res.text


async def test_a_trends_pictures_come_with_its_table_and_are_kept_with_the_message():
    months = [{"label": m, "credits": c, "debits": 1_120_000, "closing_balance": 456_000, "credit_count": 12, "debit_count": 30,
               "closing_date": "2025-04-30", "closing_page": 3, "returned_cheques": 0, "status": "confirmed"}
              for m, c in (("Apr 2025", 1_235_000), ("May 2025", 1_310_000))]
    said = {"text": "Credits rose from 12.35 lakh in Apr 2025 to 13.10 lakh in May 2025."}
    model = runner(lambda n: [ToolCallPart("get_document_trend", {})] if n == 0 else [ToolCallPart("final_result", said)])
    res, store, s = await turn(model, host(body={"months": {"rows": months}}), router_model=router({"use_case": "document_trend", "confidence": 0.9}),
                               ctx={"case_id": "1042", "document_id": "D-1"}, msg="how did the credits move?")
    assert res.terminal == "answer" and [c["id"] for c in res.charts] == ["flows", "balance"]
    assert res.charts[0]["series"][0] == {"key": "credits", "values": [12.35, 13.1]}
    kept = store.messages(s.session_id, "u1")[-1].payload
    assert kept["charts"] == res.charts


async def test_an_answer_with_no_table_has_no_pictures():
    res, store, s = await turn(GOOD, host())
    assert res.terminal == "answer" and res.charts == []
    assert "charts" not in store.messages(s.session_id, "u1")[-1].payload


async def test_a_host_that_cannot_be_read_is_said_as_that_and_not_as_nothing_found():
    res, *_ = await turn(GOOD, host(500, {}))
    words = CFG.runtime.messages
    assert res.terminal == "cannot_do" and res.text == words.cannot_do_nothing.format(missing=words.reasons.unavailable)
    assert "nothing" not in res.text

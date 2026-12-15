"""The provider's prompt cache (config/llm.yaml `prompt_cache`): what each request carries so the provider can reuse the
processed start of an earlier prompt, and the order that makes the start the same. The requests go to an httpx
MockTransport: nothing leaves the test."""

import json
from pathlib import Path

import httpx
import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import FunctionModel

from copilot.config import load_dir
from copilot.identity import Principal
from copilot.models import build_model
from copilot.recording import SamplingRefused, assert_sampling, cache_settings, request_key, sampling_settings
from copilot.router import _instructions as router_instructions
from copilot.runner import handle_turn
from copilot.store import Store
from copilot.tools import ToolCaller

CFG = load_dir(Path(__file__).resolve().parent.parent / "config")
LLM = CFG.llm
CTX = {"case_id": "1042", "document_id": "DOC-7"}
NOW = lambda: "2026-12-15T10:00:00"  # noqa: E731
ANALYST = Principal("u1", "analyst", frozenset({"case.read", "data.read"}), "t")
CONTENT = {"document": "Bank statement", "identified": True, "type_names": ["Bank statement"], "page_text": "complete",
           "fields": [{"label": "Account holder", "value": "Kestrel Tools", "page": 1, "status": "confirmed"}]}


def with_cache(**prompt_cache):
    return LLM.model_copy(update={"prompt_cache": LLM.prompt_cache.model_copy(update=prompt_cache)})


def test_the_key_is_the_same_for_one_document_differs_for_another_and_names_nothing():
    key = cache_settings(LLM, CTX)["openai_prompt_cache_key"]
    assert key == cache_settings(LLM, dict(CTX))["openai_prompt_cache_key"]
    assert key != cache_settings(LLM, {**CTX, "document_id": "DOC-8"})["openai_prompt_cache_key"]
    assert key != cache_settings(LLM, {"case_id": "1042"})["openai_prompt_cache_key"]
    assert len(key) == 32 and all(c in "0123456789abcdef" for c in key) and "1042" not in key
    assert "openai_prompt_cache_retention" not in cache_settings(LLM, CTX)  # not configured: the model's default
    assert cache_settings(with_cache(key="none"), CTX) == {}
    assert cache_settings(LLM, {}) == {}  # no open case: no key
    assert cache_settings(with_cache(retention="24h"), CTX)["openai_prompt_cache_retention"] == "24h"


def test_only_the_configured_cache_settings_pass_the_sampling_check():
    assert_sampling({**sampling_settings(LLM), **cache_settings(LLM, CTX)}, LLM)
    with pytest.raises(SamplingRefused):  # a key while none is configured
        assert_sampling({"openai_prompt_cache_key": cache_settings(LLM, CTX)["openai_prompt_cache_key"]}, with_cache(key="none"))
    with pytest.raises(SamplingRefused):  # a key that is not a hash could carry a name
        assert_sampling({"openai_prompt_cache_key": "Kestrel Tools"}, LLM)
    with pytest.raises(SamplingRefused):  # a retention not configured
        assert_sampling({"openai_prompt_cache_retention": "24h"}, LLM)
    with pytest.raises(SamplingRefused):
        assert_sampling({"openai_prompt_cache_retention": "24h"}, with_cache(retention="in_memory"))
    assert_sampling({"openai_prompt_cache_retention": "24h"}, with_cache(retention="24h"))


def test_the_cache_settings_never_change_a_recordings_key():
    asked = [ModelRequest(parts=[UserPromptPart("What does this document say?")])]
    plain = request_key("gpt-5.4-nano", asked, sampling_settings(LLM), ModelRequestParameters())
    cached = request_key("gpt-5.4-nano", asked, {**sampling_settings(LLM), **cache_settings(with_cache(retention="24h"), CTX)},
                         ModelRequestParameters())
    assert plain == cached


def test_the_router_names_the_previous_question_only_while_a_conversation_is_under_way():
    note = CFG.runtime.router.previous_note.format(question="how did revenue move?")
    assert note in router_instructions(CFG, "document_trend", CTX, previous="how did revenue move?")
    assert note not in router_instructions(CFG, None, CTX, previous="how did revenue move?")
    assert "previous question" not in router_instructions(CFG, "document_trend", CTX, previous=None)


class Transport:
    """Answers every request with the model's final answer; keeps each request's body."""

    def __init__(self, text):
        self.text, self.bodies = text, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        args = json.dumps({"text": self.text, "rows": [], "sources": ["get_document_content"]})
        return httpx.Response(200, json={
            "id": "c", "object": "chat.completion", "created": 0, "model": LLM.runner_model,
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "final_result", "arguments": args}}]}}],
            "usage": {"prompt_tokens": 1500, "completion_tokens": 20, "total_tokens": 1520,
                      "prompt_tokens_details": {"cached_tokens": 1024}}})


async def test_each_question_about_a_document_starts_with_everything_the_previous_one_sent(monkeypatch, tmp_path):
    monkeypatch.setenv(LLM.api_key_env, "sk-test")
    store = Store(tmp_path / "copilot.sqlite3")
    transport = Transport("The account holder is Kestrel Tools (page 1).")
    runner = build_model(LLM, "runner", store=store, mode="live", now=NOW, http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)))
    router = FunctionModel(lambda m, i: ModelResponse(parts=[ToolCallPart("final_result", {"use_case": "ask_document", "confidence": 0.9})]))
    hits = []

    def engine(req):
        hits.append(req.url.path)
        return httpx.Response(200, json=CONTENT)

    caller = ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(engine)), now=NOW)
    session = store.create_session("u1", NOW(), dict(CTX))
    for question in ("Whose account is this?", "Which page says so?"):
        res = await handle_turn(CFG, router_model=router, runner_model=runner, caller=caller, store=store,
                                principal=ANALYST, session=session, message=question, now=NOW)
        assert res.terminal == "answer"

    first, second = transport.bodies  # one model request a question: the document was read before it
    assert hits == ["/api/cases/1042/documents/DOC-7/content"] * 2
    system = first["messages"][0]["role"]
    assert system in ("system", "developer")
    assert [m["role"] for m in first["messages"]] == [system, "assistant", "tool", system, "user"]
    rules = CFG.prompts["ask_document.md"].strip()
    assert first["messages"][0]["content"] == CFG.prompts[CFG.runtime.role].strip() + "\n\n" + rules  # role and rules start it
    assert first["messages"][1]["tool_calls"][0]["id"] == first["messages"][2]["tool_call_id"] == "lookup_1"
    assert "Kestrel Tools" in first["messages"][2]["content"] and first["messages"][4]["content"] == "Whose account is this?"
    assert first["messages"][3]["content"] == rules  # given again next to the question, after the long document
    # The role and rules and the document start the second request unchanged (the part the provider has processed
    # already and can reuse); then the first question and its answer, the rules again and the new question.
    assert second["messages"][:3] == first["messages"][:3]
    assert [m["role"] for m in second["messages"][3:]] == ["user", "assistant", system, "user"]
    assert second["messages"][3]["content"] == "Whose account is this?" and second["messages"][6]["content"] == "Which page says so?"
    assert second["tools"] == first["tools"]
    assert first["prompt_cache_key"] == second["prompt_cache_key"] == cache_settings(LLM, CTX)["openai_prompt_cache_key"]
    assert "prompt_cache_retention" not in first and (first["temperature"], first["seed"]) == (LLM.temperature, LLM.seed)
    # What the provider reused is in the call log.
    assert [r["cached_tokens"] for r in store.model_log()] == [1024, 1024]

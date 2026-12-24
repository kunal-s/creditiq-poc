"""The Azure and OpenAI adapters: what is sent, and how each failure is handled."""

import json

import httpx
import pytest

from assistant.model import ModelError, body, parse, request_hash
from assistant.model.azure import AzureChat
from assistant.model.openai_chat import OpenAIChat, kind_of
from assistant.model.recorder import deadline_in, provider_for

from .fakes import completion


def llm(cfg, **kw):
    data = cfg.llm.model_dump()
    data.update(base_url="https://unit-test.openai.azure.com/openai/v1", **kw)
    return type(cfg.llm)(**data)


class Fake:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


async def no_sleep(_):
    return None


def adapter(cfg, fake, cls=AzureChat, key="k-test", **kw):
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return cls(llm(cfg, **kw), http, key, sleep=no_sleep)


async def test_azure_sends_api_key_header_and_deployment(cfg):
    fake = Fake(httpx.Response(200, json=completion(text="hi")))
    rows = []
    a = adapter(cfg, fake)
    await a.send(body(a.request_model, 0, 1, [{"role": "user", "content": "x"}], [], "auto"), deadline_in(30), rows.append)
    req = fake.requests[0]
    assert str(req.url) == "https://unit-test.openai.azure.com/openai/v1/chat/completions"
    assert req.headers["api-key"] == "k-test" and "authorization" not in req.headers
    sent = json.loads(req.content)
    assert sent["model"] == cfg.llm.deployment and set(sent) == {"model", "messages", "temperature", "seed"}
    assert rows[0]["status"] == "ok" and rows[0]["cached_tokens"] == 400


async def test_openai_uses_bearer_and_model_id(cfg):
    fake = Fake(httpx.Response(200, json=completion(text="hi")))
    a = adapter(cfg, fake, cls=OpenAIChat, provider="openai", deployment=None)
    await a.send({"model": a.request_model, "messages": []}, deadline_in(30), lambda r: None)
    assert fake.requests[0].headers["authorization"] == "Bearer k-test"
    assert json.loads(fake.requests[0].content)["model"] == cfg.llm.model


async def test_missing_key_or_placeholder_endpoint_never_calls(cfg):
    fake = Fake()
    with pytest.raises(ModelError) as e:
        await adapter(cfg, fake, key=None).send({}, deadline_in(30), lambda r: None)
    assert e.value.code == "model_unavailable"
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    placeholder = cfg.llm.model_copy(update={"base_url": "https://your-resource.openai.azure.com/openai/v1"})
    with pytest.raises(ModelError):
        await AzureChat(placeholder, http, "k").send({}, deadline_in(30), lambda r: None)
    assert fake.requests == []


async def test_server_errors_are_retried_then_succeed(cfg):
    fake = Fake(httpx.Response(503), httpx.ConnectError("x"), httpx.Response(200, json=completion(text="ok")))
    rows = []
    out = await adapter(cfg, fake).send({}, deadline_in(30), rows.append)
    assert parse(out).text == "ok" and [r["status"] for r in rows] == ["error", "error", "ok"]


async def test_server_errors_give_up_after_the_attempts(cfg):
    fake = Fake(*[httpx.Response(500)] * 3)
    with pytest.raises(ModelError) as e:
        await adapter(cfg, fake).send({}, deadline_in(30), lambda r: None)
    assert e.value.code == "model_unavailable" and len(fake.requests) == 3


async def test_rate_limit_waits_as_asked_and_quota_never_retries(cfg):
    fake = Fake(httpx.Response(429, headers={"retry-after": "1"}, json={"error": {"code": "rate_limit"}}),
                httpx.Response(200, json=completion(text="ok")))
    await adapter(cfg, fake).send({}, deadline_in(30), lambda r: None)
    assert len(fake.requests) == 2
    fake = Fake(httpx.Response(429, json={"error": {"code": "insufficient_quota", "message": "quota"}}))
    with pytest.raises(ModelError) as e:
        await adapter(cfg, fake).send({}, deadline_in(30), lambda r: None)
    assert e.value.code == "model_out_of_credit" and len(fake.requests) == 1


async def test_a_long_wait_is_not_taken(cfg):
    fake = Fake(httpx.Response(429, headers={"retry-after": "600"}))
    with pytest.raises(ModelError) as e:
        await adapter(cfg, fake).send({}, deadline_in(30), lambda r: None)
    assert e.value.code == "model_rate_limited"


@pytest.mark.parametrize("status, payload, kind", [
    (401, {}, "auth"), (404, {}, "not_configured"), (400, {"error": {"code": "content_filter"}}, "content_filter"),
    (400, {"error": {"message": "bad"}}, "bad_request"), (429, {"error": {"message": "credit balance is too low"}}, "quota"),
    (408, {}, "timeout"),
])
def test_failure_kinds(status, payload, kind):
    assert kind_of(httpx.Response(status, json=payload)) == kind


async def test_the_breaker_opens_after_repeated_failures(cfg):
    fake = Fake(*[httpx.Response(500)] * 10)
    a = adapter(cfg, fake, retry={**cfg.llm.retry.model_dump(), "breaker_failures": 2, "server_attempts": 1})
    for _ in range(2):
        with pytest.raises(ModelError):
            await a.send({}, deadline_in(30), lambda r: None)
    with pytest.raises(ModelError) as e:
        await a.send({}, deadline_in(30), lambda r: None)
    assert e.value.kind == "breaker_open" and len(fake.requests) == 2


async def test_no_time_left_means_no_call(cfg):
    fake = Fake()
    with pytest.raises(ModelError):
        await adapter(cfg, fake).send({}, deadline_in(0), lambda r: None)
    assert fake.requests == []


def test_content_filter_and_unreadable_answers():
    with pytest.raises(ModelError) as e:
        parse({"choices": [{"message": {}, "finish_reason": "content_filter"}]})
    assert e.value.code == "model_refused"
    with pytest.raises(ModelError):
        parse({"choices": []})


def test_request_hash_ignores_nothing_that_matters():
    a = request_hash("azure", "m", 0, 1, [{"role": "user", "content": "x"}], [], "auto")
    assert a == request_hash("azure", "m", 0, 1, [{"content": "x", "role": "user"}], [], "auto")
    assert a != request_hash("azure", "m", 0, 2, [{"role": "user", "content": "x"}], [], "auto")
    assert a != request_hash("azure", "m", 0, 1, [{"role": "user", "content": "x"}], [], "none")


def test_provider_reads_the_key_from_the_environment(cfg, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "from-env")
    p = provider_for(cfg.llm, None)
    assert isinstance(p, AzureChat) and p.key == "from-env"

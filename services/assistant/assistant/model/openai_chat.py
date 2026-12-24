"""OpenAI-compatible chat completions with tool calling, over plain httpx. How a failed call is retried follows
llm.yaml `retry`: a per-minute rate limit waits as asked (never past max_wait_s or the turn's time left); a server
error or timeout is retried with backoff and counts toward the circuit breaker; out of credit, a refused key, a
wrong deployment and a bad request are not retried. Never logs the key or the request."""

from __future__ import annotations

import asyncio
import json
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import httpx

from ..config import LlmConfig
from . import ModelError

_CREDIT = re.compile(r"billing|credit balance|credit_balance|exceeded your current quota|insufficient_quota|per\s*day|daily", re.I)
_LINK = re.compile(r"https?://\S+")
PLACEHOLDER = "your-resource"


@dataclass
class Breaker:
    failures_to_open: int
    cooldown_s: float
    failures: int = 0
    opened_at: float | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def allow(self, now: float) -> bool:
        with self.lock:
            return self.opened_at is None or now - self.opened_at >= self.cooldown_s

    def success(self) -> None:
        with self.lock:
            self.failures, self.opened_at = 0, None

    def failure(self, now: float) -> None:
        with self.lock:
            self.failures += 1
            if self.failures >= self.failures_to_open:
                self.opened_at = now


_breakers: dict[tuple[str, str], Breaker] = {}
_breakers_lock = threading.Lock()


def breaker(cfg: LlmConfig) -> Breaker:
    key = (cfg.base_url.rstrip("/"), cfg.model)
    with _breakers_lock:
        b = _breakers.get(key)
        if b is None or (b.failures_to_open, b.cooldown_s) != (cfg.retry.breaker_failures, cfg.retry.breaker_cooldown_s):
            b = _breakers[key] = Breaker(cfg.retry.breaker_failures, cfg.retry.breaker_cooldown_s)
        return b


def reset_breakers() -> None:
    with _breakers_lock:
        _breakers.clear()


def _error(resp: httpx.Response) -> tuple[str | None, str]:
    try:
        data = resp.json()
    except ValueError:
        return None, resp.text[:300]
    err = data.get("error") if isinstance(data, dict) and isinstance(data.get("error"), dict) else data
    if not isinstance(err, dict):
        return None, ""
    return (str(err["code"]) if err.get("code") is not None else (str(err["type"]) if err.get("type") else None),
            str(err.get("message") or ""))


def kind_of(resp: httpx.Response) -> str:
    """The failure kind of an HTTP answer (the same kinds as the engine's model_retry.py)."""
    code, message = _error(resp)
    status = resp.status_code
    if status == 429:
        if code in ("insufficient_quota", "credit_balance_exhausted", "billing_hard_limit_reached") or _CREDIT.search(_LINK.sub("", message)):
            return "quota"
        return "rate_limit_minute"
    if status in (500, 502, 503, 504, 409):
        return "server_unavailable"
    if status == 408:
        return "timeout"
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "not_configured"
    if status == 400 and (code == "content_filter" or "content management policy" in message.lower()):
        return "content_filter"
    return "bad_request"


def wait_asked(resp: httpx.Response) -> float | None:
    for name, scale in (("retry-after-ms", 1000), ("retry-after", 1)):
        value = resp.headers.get(name)
        if value:
            try:
                return float(value) / scale
            except ValueError:
                continue
    return None


CODES = {"quota": "model_out_of_credit", "rate_limit_minute": "model_rate_limited", "content_filter": "model_refused"}
MESSAGES = {"quota": "the model account is out of credit", "rate_limit_minute": "the model is busy just now",
            "auth": "the model key was refused", "not_configured": "the model or deployment was not found",
            "content_filter": "the model declined to answer", "bad_request": "the model refused the request",
            "server_unavailable": "the model could not be reached", "timeout": "the model did not answer in time"}


class OpenAIChat:
    """A chat-completions endpoint. `send` posts one body with retries; `on_attempt` gets one log row per attempt."""

    provider = "openai"

    def __init__(self, cfg: LlmConfig, http: httpx.AsyncClient, key: str | None, sleep: Callable = asyncio.sleep):
        self.cfg, self.http, self.key, self.sleep = cfg, http, key, sleep

    @property
    def request_model(self) -> str:
        return self.cfg.model

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}

    def url(self) -> str:
        return self.cfg.base_url.rstrip("/") + "/chat/completions"

    async def send(self, body: dict, deadline: float, on_attempt: Callable[[dict], None]) -> dict:
        if not self.key:
            raise ModelError("model_unavailable", "not_configured", f"the model key ({self.cfg.api_key_env}) is not set")
        if PLACEHOLDER in self.cfg.base_url:
            raise ModelError("model_unavailable", "not_configured", "the model endpoint is not set in llm.yaml")
        retry, brk = self.cfg.retry, breaker(self.cfg)
        server_tries = rate_tries = 0
        attempt = 0
        while True:
            attempt += 1
            now = time.monotonic()
            left = deadline - now
            if left <= 0.5:
                raise ModelError("model_unavailable", "timeout", "no time left for the model")
            if not brk.allow(now):
                on_attempt({"attempt": attempt, "status": "error", "kind": "breaker_open", "error_code": "breaker_open"})
                raise ModelError("model_unavailable", "breaker_open", "the model has failed several times; waiting before trying again")
            started = time.monotonic()
            try:
                resp = await self.http.post(self.url(), headers=self.headers(), content=json.dumps(body),
                                            timeout=min(self.cfg.timeout_s, left))
                kind = None if resp.status_code == 200 else kind_of(resp)
            except asyncio.CancelledError:       # the turn ran out of time mid-call: the call may still be billed
                on_attempt({"attempt": attempt, "status": "error", "kind": "cancelled", "error_code": "cancelled",
                            "latency_ms": int((time.monotonic() - started) * 1000)})
                raise
            except httpx.TimeoutException:
                resp, kind = None, "timeout"
            except httpx.TransportError:
                resp, kind = None, "server_unavailable"
            latency = int((time.monotonic() - started) * 1000)
            status = resp.status_code if resp is not None else None
            if kind is None:
                try:
                    data = resp.json()
                except ValueError as e:
                    on_attempt({"attempt": attempt, "status": "error", "kind": "bad_response", "error_code": "bad_response",
                                "http_status": status, "latency_ms": latency})
                    raise ModelError("model_unavailable", "bad_response", "the model's answer could not be read") from e
                brk.success()
                usage = data.get("usage") or {}
                on_attempt({"attempt": attempt, "status": "ok", "http_status": status, "latency_ms": latency,
                            "input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
                            "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                            "total_tokens": usage.get("total_tokens")})
                return data
            asked = wait_asked(resp) if resp is not None else None
            on_attempt({"attempt": attempt, "status": "error", "kind": kind, "error_code": kind, "http_status": status,
                        "latency_ms": latency, "retry_after_s": asked})
            if kind in ("server_unavailable", "timeout"):
                brk.failure(time.monotonic())
                server_tries += 1
                if server_tries >= retry.server_attempts:
                    raise ModelError("model_unavailable", kind, MESSAGES[kind])
                base = retry.server_backoff_s[min(server_tries - 1, len(retry.server_backoff_s) - 1)] if retry.server_backoff_s else 1
                wait = base * (1 + random.uniform(-retry.backoff_jitter, retry.backoff_jitter))
            elif kind == "rate_limit_minute":
                rate_tries += 1
                wait = asked if asked is not None else retry.rate_limit_wait_s
                if rate_tries >= retry.rate_limit_attempts or wait > retry.max_wait_s:
                    raise ModelError("model_rate_limited", kind, MESSAGES[kind])
            else:
                raise ModelError(CODES.get(kind, "model_unavailable"), kind, MESSAGES.get(kind, "the model call failed"))
            if wait >= deadline - time.monotonic() - 0.5:
                raise ModelError(CODES.get(kind, "model_unavailable"), kind, MESSAGES[kind])
            await self.sleep(max(wait, 0))

"""The model interface (plan 5.11): one call, `complete(messages, tools, tool_choice)`, answered with tool calls or
text plus token counts. Only `model`, `messages`, `tools`, `tool_choice`, `temperature` and `seed` are ever sent
(CLAUDE.md rule 6). `request_hash` names a request for record and replay: SHA-256 of its canonical JSON, with no
time, chat id, message id or user id in it."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

ALLOWED_KEYS = frozenset({"model", "messages", "tools", "tool_choice", "temperature", "seed"})


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ModelReply:
    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None


class ModelError(Exception):
    """A model call that failed after the retry policy. `code` is the API error the turn ends with
    (model_unavailable, model_out_of_credit, model_rate_limited) or "model_refused" (a content filter), and
    `kind` the failure kind for the call log."""

    def __init__(self, code: str, kind: str, message: str):
        super().__init__(message)
        self.code, self.kind = code, kind


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_hash(provider: str, model: str, temperature: float, seed: int | None, messages: list, tools: list,
                 tool_choice: str) -> str:
    return hashlib.sha256(canonical({"provider": provider, "model": model, "temperature": temperature, "seed": seed,
                                     "messages": messages, "tools": tools, "tool_choice": tool_choice}).encode()).hexdigest()


def body(model: str, temperature: float, seed: int | None, messages: list, tools: list, tool_choice: str) -> dict:
    out: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
    if seed is not None:
        out["seed"] = seed
    if tools:
        out["tools"] = tools
        out["tool_choice"] = tool_choice
    assert set(out) <= ALLOWED_KEYS, "only the allowed request keys may be sent"
    return out


def parse(response: dict) -> ModelReply:
    """A chat-completions response as a ModelReply."""
    try:
        choice = (response.get("choices") or [])[0]
        message = choice.get("message") or {}
    except (IndexError, AttributeError) as e:
        raise ModelError("model_unavailable", "bad_response", "the model's answer could not be read") from e
    if choice.get("finish_reason") == "content_filter":
        raise ModelError("model_refused", "content_filter", "the model declined to answer")
    calls = []
    for c in message.get("tool_calls") or []:
        fn = (c or {}).get("function") or {}
        if fn.get("name"):
            calls.append(ToolCall(str(c.get("id") or ""), str(fn["name"]), str(fn.get("arguments") or "")))
    usage = response.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    return ModelReply(message.get("content"), calls, usage.get("prompt_tokens"), details.get("cached_tokens"),
                      usage.get("completion_tokens"))

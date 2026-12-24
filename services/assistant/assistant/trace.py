"""The trace of one question: every step the agent took, in order, so a wrong answer can be followed back to the
instructions, a tool's description, a tool's input or a tool's result.

A step is a model call (the round, tools on or off, live or replayed, its tokens and time, what it returned, and the
messages added since the call before) or a round of tool calls (each call's R-id, tool, input, status, time and
result size; the results themselves are in the next model call's messages and in the tool_calls rows). The question's
totals (model calls, tool calls, rounds, tokens) and the limit that stopped it close the trace. Each step is also
logged as one `step` line, joined to the turn's `turn` line by message_id.

The trace holds only what the model was sent: identity numbers are already masked there. The instructions are not
copied into every trace; the trace names the configuration version they belong to."""

from __future__ import annotations

import json
import logging
from typing import Any

from . import masking

log = logging.getLogger("creditiq.assistant")

INSTRUCTIONS = "(the instructions of configuration {version}: config/prompts/agent.md)"
STOPS = ("tool_limit", "round_limit", "token_limit", "repeats")


def _chars(messages: list[dict]) -> int:
    n = 0
    for m in messages:
        n += len(m.get("content") or "")
        for tc in m.get("tool_calls") or []:
            n += len(((tc or {}).get("function") or {}).get("arguments") or "")
    return n


class Trace:
    """Collects the steps of one question while the agent runs; `data()` is what the store keeps."""

    def __init__(self, message_id: str, config_version: str, *, keep_messages: bool = True,
                 max_message_chars: int = 20000, limits: dict | None = None):
        self.message_id, self.config_version = message_id, config_version
        self.keep, self.cap = keep_messages, max_message_chars
        self.limits = limits or {}
        self.steps: list[dict] = []
        self.tokens = {"input": 0, "cached": 0, "output": 0}
        self.model_calls = self.tool_calls = self.rounds = 0
        self.stopped_by: str | None = None
        self.check: dict | None = None
        self._sent = 0                      # messages already shown in an earlier step

    # --- steps ---------------------------------------------------------------------------------------------------

    def model(self, *, round_no: int, tools_on: bool, reply: Any, rows: list[dict], messages: list[dict],
              returned: dict) -> None:
        """A model call: `rows` are its call-log rows (one per attempt), `messages` all it was sent."""
        self.model_calls += 1
        for key, attr in (("input", "input_tokens"), ("cached", "cached_tokens"), ("output", "output_tokens")):
            self.tokens[key] += int(getattr(reply, attr, None) or 0)
        last = rows[-1] if rows else {}
        step = {"step": len(self.steps) + 1, "kind": "model", "round": round_no, "tools": "on" if tools_on else "off",
                "source": last.get("source"), "attempts": len(rows) or 1,
                "ms": sum(int(r.get("latency_ms") or 0) for r in rows),
                "input_tokens": getattr(reply, "input_tokens", None),
                "cached_tokens": getattr(reply, "cached_tokens", None),
                "output_tokens": getattr(reply, "output_tokens", None),
                "returned": returned}
        new = messages[self._sent:]
        if self.keep:
            step["sent"] = [self._shown(m) for m in new]
        else:
            step["sent_count"] = len(new)
        step["sent_chars"] = _chars(new)
        self._sent = len(messages)
        self.steps.append(step)
        self._log(step, returned=_returned_word(returned))

    def tools(self, *, round_no: int, batch: list[Any]) -> None:
        """A round of tool calls, as the runner ran (or refused) them."""
        self.rounds = max(self.rounds, round_no)
        calls = []
        for c in batch:
            item = {"r_id": c.r_id, "tool": c.name, "input": _parsed(c.raw_args), "status": c.result.get("status"),
                    "ms": c.ms, "result_chars": len(json.dumps(c.result, ensure_ascii=False))}
            if c.repeat_of:
                item["repeat_of"] = c.repeat_of
            elif c.ran:
                self.tool_calls += 1
            if c.result.get("status") in ("refused", "error"):
                item["reason"] = c.result.get("reason")
            calls.append(item)
        step = {"step": len(self.steps) + 1, "kind": "tools", "round": round_no, "calls": calls}
        self.steps.append(step)
        self._log(step, tools=",".join(f"{c['tool']}:{c['status']}" for c in calls))

    def stop(self, why: str, *, spent: int | None = None, next_estimate: int | None = None) -> None:
        """The limit that turned the tools off before the final answer."""
        if self.stopped_by is None:
            self.stopped_by = why
            step: dict[str, Any] = {"step": len(self.steps) + 1, "kind": "stop", "why": why}
            if spent is not None:
                step.update(tokens_spent=spent, next_call_estimate=next_estimate)
            self.steps.append(step)
            self._log(step)

    def checked(self, verdict: Any) -> None:
        self.check = {"confidence": verdict.confidence, "notes": list(getattr(verdict, "notes", []) or []),
                      "no_data": bool(getattr(verdict, "no_data", False))}

    # --- output ----------------------------------------------------------------------------------------------------

    def data(self) -> dict:
        total = self.tokens["input"] + self.tokens["output"]
        return {"message_id": self.message_id, "config_version": self.config_version, "limits": self.limits,
                "totals": {"model_calls": self.model_calls, "tool_calls": self.tool_calls, "rounds": self.rounds,
                           "tokens": {**self.tokens, "total": total}},
                "stopped_by": self.stopped_by, "check": self.check, "steps": self.steps}

    def _shown(self, m: dict) -> dict:
        out: dict[str, Any] = {"role": m.get("role")}
        content = m.get("content")
        if m.get("role") == "system" and self.steps == [] and content and not content.startswith("Case card"):
            content = INSTRUCTIONS.format(version=self.config_version)
        if content is not None:
            out["content"] = content if len(content) <= self.cap else content[:self.cap] + f"… (+{len(content) - self.cap} chars)"
        if m.get("tool_calls"):
            out["tool_calls"] = [{"id": tc.get("id"), "name": (tc.get("function") or {}).get("name"),
                                  "arguments": _parsed((tc.get("function") or {}).get("arguments"))}
                                 for tc in m["tool_calls"]]
        if m.get("tool_call_id"):
            out["tool_call_id"] = m["tool_call_id"]
        return out

    def _log(self, step: dict, **extra: Any) -> None:
        line = {"event": "step", "message_id": self.message_id, "step": step["step"], "kind": step["kind"]}
        for key in ("round", "tools", "source", "input_tokens", "cached_tokens", "output_tokens", "ms", "why"):
            if key in step:
                line[key] = step[key]
        line.update(extra)
        log.info(json.dumps(line, ensure_ascii=False))


def _parsed(raw: str | None) -> Any:
    if not raw or not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _returned_word(returned: dict) -> str:
    if returned.get("tool_calls"):
        return "tools:" + ",".join(t["name"] for t in returned["tool_calls"])
    return returned.get("kind", "answer")


def _swept(value: Any) -> Any:
    """Every string in a value with identity numbers masked, as the answer is before it is stored."""
    if isinstance(value, str):
        return masking.sweep(value)
    if isinstance(value, dict):
        return {k: _swept(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_swept(v) for v in value]
    return value


def returned_of(reply: Any, parsed_ok: bool | None) -> dict:
    """What a model call returned, for its step: the tools it asked for, or an answer (or text that is not one).
    Masked like the stored answer: the model sees masked data but could still write an identity number."""
    if reply.tool_calls:
        return {"kind": "tools", "tool_calls": [{"name": tc.name, "arguments": _swept(_parsed(tc.arguments))}
                                                for tc in reply.tool_calls]}
    text = reply.text or ""
    return {"kind": "answer" if parsed_ok else "not_json", "text": masking.sweep(text[:4000])}
